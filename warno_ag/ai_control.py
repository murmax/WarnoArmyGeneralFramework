"""Choose stock strategic control or an explicit campaign exception."""
def mission_cooperates(compiled, side, attackers=()):
    policy = compiled['campaign'].get('ai_policy', {})
    if set(attackers).intersection(policy.get('regimental_attacks', [])):
        return False
    return policy.get('cooperate_by_side', {}).get(side, policy.get('cooperate', False))


def recovery_target(policy, side, members):
    """Only assigned formations break off their current mission after a loss."""
    assigned = policy.get('recapture_units', {}).get(side)
    if assigned is not None and not set(assigned).intersection(members):
        return None
    return policy.get('recapture_if_lost', {}).get(side)


def objective_radii(policy, target, attack, waypoint):
    # A long transit tolerance is useful on roads, but can stop a formation
    # several AP cells outside the actual capture point.
    radius = policy.get('objective_radius_gru', {}).get(target)
    if radius is not None:
        waypoint = min(waypoint, radius)
    return attack, waypoint


def native_controlled(compiled,side,members):
    policy=compiled['campaign'].get('ai_policy',{})
    return (side in policy.get('native_controller_sides',[]) and
            not any(member in policy.get('scripted_exceptions',[]) for member in members))


def validate_attachments(policy, production):
    """Late arrivals may join a command that is guaranteed to have started."""
    links = policy.get("attach_to", {})
    if not isinstance(links, dict) or (links and not policy.get("refresh_each_turn")):
        raise ValueError("AI attach_to requires a mapping and per-turn missions")
    cards = {member: card for card in production["groups"] if card.get("member_ai")
             for member in card["battalions"]}
    for member, leader in links.items():
        if (not isinstance(leader, str) or leader in links or leader not in cards or member not in cards):
            raise ValueError("AI attachment requires distinct production members without chains")
        src, dst = cards[member], cards[leader]
        side = dst["side"]
        if (src["side"] != side or side in policy.get("native_controller_sides", [])
                or src is not dst and (dst["turn"] >= src.get("ai_advance", {}).get("turn", src["turn"])
                                       or dst.get("when") or dst.get("required_flag"))):
            raise ValueError("AI attachment requires an available command on the same side")
        if (member in policy.get("phase_orders", {}) or member in policy.get("interceptions", {})
                or member in policy.get("recapture_units", {}).get(side, [])):
            raise ValueError("An attached battalion follows the commander's orders")
        assault = ("attack", "counterattack")
        if (dst["member_ai"].get(leader, dst["ai"])["type"] not in assault or
                src["member_ai"].get(member, src["ai"])["type"] not in (*assault, "support")):
            raise ValueError("Only combat units and their support can join an assault commander")
    restricted = policy.get("regimental_attacks", [])
    if (not isinstance(restricted, list) or any(not isinstance(m, str) or m not in links.values()
                                                for m in restricted)
            or len(set(restricted)) != len(restricted)):
        raise ValueError("Regimental attacks need distinct attached group leaders")
