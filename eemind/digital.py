"""Static four-wire SPI and GPIO checks on verified, wired declarations."""
from collections import defaultdict


def spi_ports(pins, wired, groups):
    """In this profile one connector represents one complete SPI port."""
    ports = defaultdict(list)
    peers = defaultdict(set)
    for group in groups:
        ends = {tuple(ep[:2]) for ep in group if tuple(ep) in wired
                and pins[tuple(ep)].get("declaration", {}).get("protocol") == "SPI"}
        for port in ends:
            peers[port].add(frozenset(ends))
    for endpoint in sorted(wired):
        fact = pins[endpoint].get("declaration")
        if fact and fact["status"] == "declared" and fact["protocol"] == "SPI":
            ports[endpoint[:2]].append(fact)
    return ports, peers


def review_spi(declared, context, complete, add):
    ports, peers = context
    signals = {f["signal"] for _, f in declared}
    if len(signals) > 1:
        mapped = "、".join(f"{'/'.join(e)}={f['signal']}" for e, f in declared)
        add("error", "SPI-01", f"四线 SPI 信号混接（{mapped}）")
    if not complete:
        return
    participants = {tuple(e[:2]) for e, _ in declared}
    controllers, peripherals = [], []
    for port in sorted(participants):
        facts = ports[port]
        roles = {f.get("spi_role") for f in facts}
        if len(roles) != 1 or None in roles:
            add("unknown", "SPI-02", f"{'/'.join(port)} 的控制端/外设角色缺失或不一致")
        if sorted(f["signal"] for f in facts) != ["CS", "MISO", "MOSI", "SCK"]:
            add("unknown", "SPI-03", f"{'/'.join(port)} 未接齐四种信号或存在重复信号")
        elif len(peers[port]) > 1:
            add("unknown", "SPI-06", f"{'/'.join(port)} 各信号的对端集合不同，请核对总线与片选归属")
        if len(roles) != 1 or None in roles:
            continue
        target = controllers if "controller" in roles else peripherals
        target.append(port)
    all_roles = len(controllers) + len(peripherals) == len(participants)
    if len(controllers) > 1:
        add("unknown", "SPI-04", "多个控制端接入，需核实是否同一信号引出或存在仲裁")
    elif all_roles and not controllers:
        add("unknown", "SPI-04", "没有已声明的控制端，请核对时钟与片选来源")
    if signals == {"CS"} and len(peripherals) > 1:
        add("unknown", "SPI-05", "多个外设端口共用片选，需核实广播、级联及 MISO 互斥")
    elif signals == {"MISO"} and len(peripherals) > 1:
        add("unknown", "SPI-05", "多个外设共享 MISO，需核实未选中时是否高阻")


def review_gpio(declared, complete, add):
    # A board net can be broken out on multiple headers. Count it only once.
    nets = defaultdict(set)
    for ep, fact in declared:
        nets[(ep[0], fact["net"])].add((fact["signal"], fact.get("drive")))
    outputs = []
    for (board, net), roles in sorted(nets.items()):
        if len(roles) != 1:
            add("unknown", "GPIO-01", f"{board}/{net} 的重复端子声明不一致")
            continue
        role, drive = next(iter(roles))
        if role == "BIDIR" or (role == "OUT" and not drive):
            add("unknown", "GPIO-01", f"{board}/{net} 的运行方向或输出驱动方式待确认")
        if role == "OUT":
            outputs.append((board + "/" + net, drive))
    push = [name for name, drive in outputs if drive == "push_pull"]
    drain = [name for name, drive in outputs if drive == "open_drain"]
    if len(push) > 1 or (push and drain):
        add("error", "GPIO-02", "固定输出存在争用风险，推挽与其他输出相连：" + "、".join(push + drain))
    elif drain:
        add("unknown", "GPIO-03", "开漏输出需确认上拉、电平与灌电流")
    elif complete and all(f["signal"] == "IN" for _, f in declared):
        add("unknown", "GPIO-04", "仅声明了输入，请确认外部驱动或偏置")
