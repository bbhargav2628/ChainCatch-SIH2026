"""
LIVE MODE tracing engine.

Fetches real transactions via the Etherscan / TRONSCAN adapters, then runs
a bounded, value-prioritized multi-hop traversal with dust filtering,
multi-heuristic clustering, public entity/VASP/bridge attribution, and
explainable risk-signal derivation.
"""
from collections import defaultdict, deque
from datetime import datetime, timezone

from . import cache, config
from .blockchain import etherscan, tronscan
from .blockchain.base import (
    BlockchainAPIError,
    InvalidAddressError,
    MissingAPIKeyError,
    NoTransactionsError,
    is_valid_ethereum_address,
    is_valid_tron_address,
)
from .dataset import lookup_public_entity, lookup_vasp

ADAPTERS = {"ethereum": etherscan, "tron": tronscan}


def _parse_iso(ts: str):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _is_dust(tx: dict) -> bool:
    amt = tx.get("amount") or 0
    asset = (tx.get("asset") or "").upper()
    if asset in ("ETH", "TRX"):
        return amt < config.MIN_NATIVE_AMOUNT
    return amt < config.MIN_TOKEN_AMOUNT


def _lookup_live_entity(address: str, chain: str):
    return lookup_public_entity(address, chain) or lookup_vasp(address, chain)


def trace_wallet(wallet: str, chain: str, since: str | None = None, direction: str = "outgoing"):
    """
    Returns (case, meta) matching the DEMO_CASES shape.
    `since` optionally filters transactions at or after an ISO-8601 UTC timestamp.
    `direction` controls traversal: 'outgoing' (destinations), 'incoming' (sources), or 'both'.
    """
    chain = (chain or "").lower().strip()
    if chain not in ADAPTERS:
        raise BlockchainAPIError(f"Unsupported chain '{chain}'. Choose ethereum or tron.", code="unsupported_chain")

    direction = (direction or "outgoing").lower().strip()
    if direction not in ("outgoing", "incoming", "both"):
        direction = "outgoing"

    wallet = wallet.strip()
    validator = is_valid_ethereum_address if chain == "ethereum" else is_valid_tron_address
    if not validator(wallet):
        raise InvalidAddressError(chain.capitalize(), wallet)

    api_key = config.ETHERSCAN_API_KEY if chain == "ethereum" else config.TRONSCAN_API_KEY
    if chain == "ethereum" and not api_key:
        raise MissingAPIKeyError("Etherscan")

    since_dt = _parse_iso(since) if since else None
    adapter = ADAPTERS[chain]

    nodes, node_ids, edges = [], {}, []
    visited = set()
    total_tx_seen = 0
    data_sources = set()
    fetch_errors = []
    vasp_endpoint_nodes = []
    bridge_hits = []
    hops_traced = 0

    def get_or_create_node(address, hop):
        key = address.lower()
        if key in node_ids:
            return node_ids[key]
        entity = _lookup_live_entity(address, chain)
        nid = f"W{len(nodes)}"
        if entity:
            cat = entity.get("category", "vasp")
            ntype = cat if cat in ("vasp", "bridge", "contract") else "vasp"
            label = entity["vasp_id"]
        else:
            ntype = "suspect" if hop == 0 else "wallet"
            label = "Suspect Wallet" if hop == 0 else f"Wallet {len(nodes)}"

        node = {
            "id": nid,
            "address": address,
            "chain": chain.capitalize(),
            "type": ntype,
            "label": label,
        }
        if entity and (entity.get("category") in ("vasp", None) or "Mixer" in entity.get("classification", "")):
            node["risk"] = "high"
        nodes.append(node)
        node_ids[key] = nid
        return nid

    get_or_create_node(wallet, 0)
    initial_dirs = ["outgoing", "incoming"] if direction == "both" else [direction]
    frontier = deque((wallet, 0, d) for d in initial_dirs)
    visited = set()  # tracks (address_lower, branch_dir)

    while frontier and len(nodes) < config.MAX_WALLETS:
        address, hop, branch_dir = frontier.popleft()
        visit_key = (address.lower(), branch_dir)
        if visit_key in visited or hop > config.MAX_HOPS:
            continue
        visited.add(visit_key)

        cached = cache.get(chain, address, config.CACHE_TTL_SECONDS)
        if cached is not None:
            txs = cached
            data_sources.add("cache")
        else:
            try:
                tx_objs = adapter.fetch_transactions(
                    address, api_key, config.MAX_TRANSACTIONS_PER_WALLET, config.REQUEST_TIMEOUT_SECONDS,
                )
            except BlockchainAPIError:
                if address.lower() == wallet.lower():
                    raise
                fetch_errors.append(address)
                continue
            txs = [t.to_dict() for t in tx_objs]
            cache.set(chain, address, txs)
            data_sources.add("live")

        if address.lower() == wallet.lower() and not txs:
            raise NoTransactionsError(chain.capitalize(), wallet)

        total_tx_seen += len(txs)
        cur_id = node_ids[address.lower()]

        # Follow transfers in branch_dir ('outgoing' or 'incoming'), filtering dust
        # and optional pre-incident history, and prioritizing larger-value flows.
        matched = []
        for t in txs:
            if branch_dir == "outgoing":
                if t["from"].lower() != address.lower() or not t["to"]:
                    continue
            else:
                if t["to"].lower() != address.lower() or not t["from"]:
                    continue
            if _is_dust(t):
                continue
            if since_dt:
                tx_dt = _parse_iso(t.get("timestamp"))
                if tx_dt and tx_dt < since_dt:
                    continue
            matched.append(t)

        # Fallback: if dust filter removed everything on the root wallet, keep non-zero transfers
        if not matched and address.lower() == wallet.lower():
            if branch_dir == "outgoing":
                matched = [t for t in txs if t["from"].lower() == address.lower() and t["to"]]
            else:
                matched = [t for t in txs if t["to"].lower() == address.lower() and t["from"]]

        matched.sort(key=lambda t: (t.get("amount") or 0.0, t.get("timestamp") or ""), reverse=True)

        for t in matched[:config.MAX_TRANSACTIONS_PER_WALLET]:
            if len(nodes) >= config.MAX_WALLETS:
                break
            counterparty = t["to"] if branch_dir == "outgoing" else t["from"]
            other_id = get_or_create_node(counterparty, hop + 1)
            edge_src = cur_id if branch_dir == "outgoing" else other_id
            edge_dst = other_id if branch_dir == "outgoing" else cur_id
            edges.append({
                "id": f"T{len(edges) + 1}",
                "source": edge_src,
                "target": edge_dst,
                "amount": t["amount"],
                "asset": t["asset"],
                "timestamp": t["timestamp"],
                "block": t["block_number"],
                "chain": chain.capitalize(),
                "tx_hash": t["tx_hash"],
            })
            hops_traced = max(hops_traced, hop + 1)

            entity = _lookup_live_entity(counterparty, chain)
            cat = entity.get("category", "vasp") if entity else None
            if entity and cat == "vasp":
                if other_id not in vasp_endpoint_nodes:
                    vasp_endpoint_nodes.append(other_id)
            elif entity and cat == "bridge":
                bridge_hits.append((other_id, entity, t))
            elif entity and cat == "contract":
                pass  # Stop expansion at known DEX/mixer contracts to avoid crawling unrelated users
            elif hop + 1 <= config.MAX_HOPS:
                frontier.append((counterparty, hop + 1, branch_dir))

    edges = _dedupe_edges(edges)
    clusters = _detect_clusters(edges)
    cross_chain = _build_cross_chain_lead(chain, bridge_hits)
    signals = _derive_signals(
        nodes, edges, hops_traced, bool(vasp_endpoint_nodes), clusters, bool(bridge_hits)
    )

    data_source = "live" if "live" in data_sources else ("cache" if data_sources else "live")
    chains_analyzed = [chain.capitalize()]
    if cross_chain and cross_chain["to_chain"] not in chains_analyzed:
        chains_analyzed.append(cross_chain["to_chain"])

    case = {
        "label": f"Live {chain.capitalize()} trace",
        "reported_wallet": wallet,
        "primary_chain": chain.capitalize(),
        "chains_analyzed": chains_analyzed,
        "nodes": nodes,
        "edges": edges,
        "clusters": clusters,
        "vasp_endpoint_node": vasp_endpoint_nodes[0] if vasp_endpoint_nodes else None,
        "vasp_endpoint_nodes": vasp_endpoint_nodes,
        "cross_chain": cross_chain,
        "signals": signals,
        "total_transactions_analyzed": total_tx_seen,
        "is_live": True,
    }
    meta = {
        "data_source": data_source,
        "adapter": "etherscan" if chain == "ethereum" else "tronscan",
        "fetch_errors": fetch_errors,
        "wallets_visited": len(visited),
    }
    return case, meta


def _build_cross_chain_lead(chain: str, bridge_hits: list):
    if not bridge_hits:
        return None
    dst_id, entity, tx = bridge_hits[0]
    targets = entity.get("target_chains") or ["TRON"]
    to_chain = "TRON" if "TRON" in targets else targets[0]
    return {
        "from_chain": chain.capitalize(),
        "to_chain": to_chain,
        "bridge_node": dst_id,
        "bridge_name": entity["name"],
        "evidence": [
            f"bridge contract detected: {entity['name']} ({entity['vasp_id']})",
            f"outgoing bridge transfer: {tx['amount']} {tx['asset']} at {tx['timestamp']} (tx {tx['tx_hash'][:18]}…)",
            f"candidate destination chains: {', '.join(targets)} — correlate matching value/time window on destination chain",
        ],
    }


def _dedupe_edges(edges):
    seen, out = set(), []
    for e in edges:
        key = (e["tx_hash"], e["asset"], e["source"], e["target"]) if e.get("tx_hash") else (
            e["source"], e["target"], e["timestamp"], e["asset"]
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def _detect_clusters(edges):
    """
    Explainable live clustering heuristics:
    1. Common destination: >=2 distinct wallets sending to the same downstream wallet.
    2. Rapid fan-out: 1 wallet splitting funds to >=3 distinct wallets within 30 minutes.
    3. Pass-through peel chain: a wallet forwarding >=85% of received volume within 60 minutes.
    """
    clusters, cid, claimed = [], 1, set()

    # 1. Common destination
    incoming = defaultdict(list)
    outgoing = defaultdict(list)
    for e in edges:
        incoming[e["target"]].append(e)
        outgoing[e["source"]].append(e)

    for target, in_edges in incoming.items():
        distinct = [e["source"] for e in in_edges]
        distinct = [w for w in dict.fromkeys(distinct) if w not in claimed]
        if len(distinct) >= 2:
            clusters.append({
                "cluster_id": f"LC{cid}",
                "wallet_ids": distinct,
                "characteristics": [
                    "multiple wallets converge on the same downstream wallet in the live trace",
                    "connected fund flows observed on-chain",
                ],
                "risk": "medium",
            })
            claimed.update(distinct)
            cid += 1

    # 2. Rapid fan-out (structuring)
    for src, out_edges in outgoing.items():
        targets = list(dict.fromkeys(e["target"] for e in out_edges))
        if len(targets) >= 3:
            times = sorted(t for t in (_parse_iso(e.get("timestamp")) for e in out_edges) if t)
            if len(times) >= 2 and (times[-1] - times[0]).total_seconds() <= 1800:
                group = [w for w in [src] + targets if w not in claimed]
                if len(group) >= 3:
                    clusters.append({
                        "cluster_id": f"LC{cid}",
                        "wallet_ids": group,
                        "characteristics": [
                            f"rapid fan-out to {len(targets)} destinations within 30 minutes",
                            "potential structuring / layering pattern",
                        ],
                        "risk": "high",
                    })
                    claimed.update(group)
                    cid += 1

    # 3. Pass-through / peel-chain wallets
    passthroughs = []
    for wid, in_edges in incoming.items():
        out_edges = outgoing.get(wid, [])
        if not out_edges or wid in claimed:
            continue
        in_amt = sum(e.get("amount") or 0 for e in in_edges)
        out_amt = sum(e.get("amount") or 0 for e in out_edges)
        if in_amt > 0 and (out_amt / in_amt) >= 0.85:
            in_t = min((t for t in (_parse_iso(e.get("timestamp")) for e in in_edges) if t), default=None)
            out_t = min((t for t in (_parse_iso(e.get("timestamp")) for e in out_edges) if t), default=None)
            if in_t and out_t and 0 <= (out_t - in_t).total_seconds() <= 3600:
                passthroughs.append(wid)
    if len(passthroughs) >= 2:
        clusters.append({
            "cluster_id": f"LC{cid}",
            "wallet_ids": passthroughs,
            "characteristics": [
                "pass-through / peel-chain behaviour (>=85% of funds forwarded within 60 min)",
                "consistent with automated or coordinated mule hopping",
            ],
            "risk": "high",
        })

    return clusters


def _derive_signals(nodes, edges, hops_traced, vasp_hit, clusters, bridge_hit=False):
    wallets = [n for n in nodes if n["type"] in ("suspect", "wallet")]
    senders = {e["source"] for e in edges}

    continuity = (len(senders) / len(wallets)) if wallets else 0.0
    proximity = max(0.0, 1 - (hops_traced / max(config.MAX_HOPS, 1))) if hops_traced else 0.3
    timing = _timing_signal(edges)
    amount_corr = _amount_signal(edges)

    return {
        "fund_flow_continuity": round(min(1.0, continuity), 2),
        "wallet_proximity": round(min(1.0, proximity), 2),
        "transaction_timing": round(timing, 2),
        "amount_correlation": round(amount_corr, 2),
        "vasp_interaction": 1.0 if vasp_hit else 0.0,
        "cluster_behavior": round(min(1.0, 0.3 + 0.25 * len(clusters)), 2) if clusters else 0.1,
        "cross_chain_signals": 0.85 if bridge_hit else 0.0,
    }


def _timing_signal(edges):
    if len(edges) < 2:
        return 0.3
    times = sorted(t for t in (_parse_iso(e.get("timestamp")) for e in edges) if t)
    if len(times) < 2:
        return 0.3
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:])]
    avg_gap = (sum(gaps) / len(gaps)) if gaps else 999
    return max(0.0, min(1.0, 1 - avg_gap / 240))


def _amount_signal(edges):
    amounts = [e["amount"] for e in edges if e.get("amount")]
    if len(amounts) < 2:
        return 0.3
    lo, hi = min(amounts), max(amounts)
    if hi == 0:
        return 0.3
    return max(0.0, min(1.0, lo / hi))
