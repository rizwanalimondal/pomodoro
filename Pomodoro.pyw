"""Pomodoro - double-click to run. Add --tray to start quietly as the taskbar pill."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from pomo.app import main
except ImportError as e:
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, f"Pomodoro needs PySide6.\n\nInstall it with:\n    pip install PySide6-Essentials\n\n({e})",
        "Pomodoro", 0x10)
    sys.exit(1)

sys.exit(main())
