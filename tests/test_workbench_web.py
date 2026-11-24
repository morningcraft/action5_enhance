"""Static copy checks for the Workbench USB reconnect notice."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkbenchWebNoticeTests(unittest.TestCase):
    def test_reboot_usb_notice_is_visible_and_actionable(self):
        html = (ROOT / "workbench/web/index.html").read_text()
        self.assertIn('id="usb-reconnect-note"', html)
        self.assertIn('重新插拔 USB 数据线', html)
        self.assertIn('仅充电/进充电', html)
        self.assertIn('不要据此判断系统未启动', html)
        css = (ROOT / "workbench/web/style.css").read_text()
        self.assertIn('.usb-reconnect-note', css)


if __name__ == "__main__":
    unittest.main()
