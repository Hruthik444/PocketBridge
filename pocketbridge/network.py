from ipaddress import ip_address

from PySide6.QtNetwork import QNetworkInterface


def local_ipv4() -> str | None:
    interface_types = QNetworkInterface.InterfaceType
    priority = {interface_types.Wifi: 0, interface_types.Ethernet: 1}
    flags = QNetworkInterface.InterfaceFlag
    candidates = []
    for interface in QNetworkInterface.allInterfaces():
        active = flags.IsUp | flags.IsRunning
        if interface.flags() & active != active or interface.flags() & flags.IsLoopBack:
            continue
        if interface.type() in (interface_types.Virtual, interface_types.Loopback):
            continue
        # Windows reports Hyper-V and WSL switches as Ethernet interfaces.
        if interface.humanReadableName().casefold().startswith("vethernet"):
            continue
        for entry in interface.addressEntries():
            address = ip_address(entry.ip().toString())
            if address.version == 4 and not (address.is_loopback or address.is_link_local or address.is_unspecified):
                candidates.append((priority.get(interface.type(), 2), interface.index(), str(address)))
    return min(candidates)[2] if candidates else None
