"""SCPI-style power supply and thermal chamber: a TCP simulator and a client.

The client refuses to talk to anything but this machine unless LAB_ALLOW_HARDWARE=1.
It enforces voltage and temperature limits before a command leaves the host.
"""
import os
import socket
import socketserver
import threading

V_LIMITS = (0.0, 0.85)
T_LIMITS = (-40.0, 125.0)
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class Bench:
    def __init__(self):
        self.volt, self.temp, self.output, self.interlock_open = 0.0, 25.0, False, False

    def handle(self, line):
        cmd, _, arg = line.strip().partition(" ")
        cmd = cmd.upper()
        if cmd == "*IDN?":
            return "SIM,BENCH-1,0,1.0"
        if cmd == "SYST:INT?":
            return "OPEN" if self.interlock_open else "CLOSED"
        if cmd in ("VOLT", "TEMP:SETP", "OUTP") and self.interlock_open:
            return "ERR -200,interlock open"
        try:
            if cmd == "VOLT":
                v = float(arg)
                if not V_LIMITS[0] <= v <= V_LIMITS[1]:
                    return "ERR -222,data out of range"
                self.volt = v
                return "OK"
            if cmd == "TEMP:SETP":
                t = float(arg)
                if not T_LIMITS[0] <= t <= T_LIMITS[1]:
                    return "ERR -222,data out of range"
                self.temp = t  # the simulator settles instantly; a real chamber does not
                return "OK"
        except ValueError:
            return "ERR -104,data type error"
        if cmd == "OUTP" and arg.upper() in ("ON", "OFF"):
            self.output = arg.upper() == "ON"
            return "OK"
        if cmd == "MEAS:VOLT?":
            return f"{self.volt if self.output else 0.0:.3f}"
        if cmd == "TEMP?":
            return f"{self.temp:.1f}"
        return "ERR -113,undefined header"


def serve(port=0):
    bench = Bench()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            for raw in self.rfile:
                self.wfile.write((bench.handle(raw.decode(errors="replace")) + "\n").encode())

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    server = socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, bench


class Client:
    def __init__(self, host, port, timeout=2.0):
        if host not in LOOPBACK and os.environ.get("LAB_ALLOW_HARDWARE") != "1":
            raise PermissionError(f"refusing to drive {host}: set LAB_ALLOW_HARDWARE=1 after a safety review")
        self.sock = socket.create_connection((host, port), timeout)
        self.io = self.sock.makefile("rw", newline="\n")

    def ask(self, command):
        self.io.write(command + "\n")
        self.io.flush()
        reply = self.io.readline().strip()
        if not reply or reply.startswith("ERR"):
            raise RuntimeError(f"{command}: {reply or 'SCPI timeout'}")
        return reply

    def set_point(self, voltage, temp_c):
        if not V_LIMITS[0] <= voltage <= V_LIMITS[1] or not T_LIMITS[0] <= temp_c <= T_LIMITS[1]:
            raise ValueError(f"set point {voltage} V, {temp_c} C is outside the safe limits")
        if self.ask("SYST:INT?") != "CLOSED":
            raise RuntimeError("interlock open")
        self.ask(f"VOLT {voltage}")
        self.ask(f"TEMP:SETP {temp_c}")
        self.ask("OUTP ON")

    def off(self):
        self.ask("OUTP OFF")

    def close(self):
        self.io.close()
        self.sock.close()
