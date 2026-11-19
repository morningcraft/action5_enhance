"""Explicit native ADB commands shared by host tools."""
import os
import shlex
import subprocess

ENV = {**os.environ, 'ADB_LIBUSB': '0'}


def run(arguments, timeout=12):
    result = subprocess.run(arguments, capture_output=True, timeout=timeout, env=ENV)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[-600:] or
                           result.stdout.decode(errors='replace')[-600:])
    return result.stdout


def adb(transport, *parameters, timeout=12):
    return run(['adb', '-t', transport, *parameters], timeout)


def shell(transport, *args, timeout=12):
    return adb(transport, 'shell', shlex.join(args), timeout=timeout).decode().strip()
