"""Resolve the paired ESP32 from the Windows hotspot's local IPv4 table."""
import ctypes
import os
import socket
import struct

BOARD_MAC = bytes.fromhex(os.getenv("SPINDLE_ESP_MAC","000000000000").replace(":","").replace("-",""))
ROW = struct.Struct("<II8s4sI")  # MIB_IPNETROW, IPv4 address in network order


def addresses(table):
    count, = struct.unpack_from("<I", table)
    result = []
    for i in range(count):
        _, length, mac, ip, kind = ROW.unpack_from(table, 4 + i * ROW.size)
        if length == 6 and mac[:6] == BOARD_MAC and kind in (3, 4):
            host = socket.inet_ntoa(ip)
            if host not in result:
                result.append(host)
    return sorted(result, key=lambda host: not host.startswith("192.168.137."))


def paired_hosts():
    override = os.getenv("SPINDLE_ESP_HOST", "").strip()
    if override:
        return [override]
    if os.name != "nt" or not any(BOARD_MAC):
        return []
    get_table = ctypes.WinDLL("iphlpapi").GetIpNetTable
    get_table.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int)
    get_table.restype = ctypes.c_uint32
    size = ctypes.c_uint32(4096)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        code = get_table(buffer, ctypes.byref(size), 0)
        if code == 0:
            return addresses(buffer)
        if code == 232:  # ERROR_NO_DATA
            return []
        if code != 122:  # ERROR_INSUFFICIENT_BUFFER
            raise ctypes.WinError(code)
    return []
