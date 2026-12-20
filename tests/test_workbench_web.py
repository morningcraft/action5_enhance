"""Static copy checks for the Workbench USB reconnect notice."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkbenchWebNoticeTests(unittest.TestCase):
    def test_reboot_usb_notice_is_visible_and_actionable(self):
        html = (ROOT / "workbench/web/index.html").read_text()
        self.assertIn('id="usb-reconnect-note"', html)
        self.assertIn('重新插拔 USB 数据线', html)
        self.assertIn('仅充电', html)
        self.assertIn('不要据此判断系统未启动', html)
        css = (ROOT / "workbench/web/style.css").read_text()
        self.assertIn('.usb-reconnect-note', css)

    def test_public_preview_surface_is_not_target_test(self):
        html = (ROOT / "workbench/web/index.html").read_text()
        self.assertIn("WORKBENCH_BUILD_LABEL", html)
        self.assertIn('id="public-preview-note"', html)
        self.assertIn("0.5.2.1 技术预览", html)
        self.assertIn('id="support-panel"', html)
        self.assertIn('id="diagnostics"', html)
        self.assertNotIn("TARGET TEST / NOT FOR PUBLICATION", html)
        self.assertNotIn("Start-PhaseB", html)

    def test_public_launchers_use_stable_bundles_and_support_matrix(self):
        camera = (ROOT / "workbench/Start-Camera.command").read_text()
        offline = (ROOT / "workbench/Start-Offline.command").read_text()
        menu = (ROOT / "workbench/Start-Menu.command").read_text()
        matrix = (ROOT / "workbench/SUPPORT_MATRIX.md").read_text()
        self.assertIn("dist/workbench-acceptance", camera)
        self.assertIn("0.5.2.1 技术预览", camera)
        self.assertIn("--public", camera)
        self.assertIn("dist/workbench-acceptance", offline)
        self.assertIn("0.5.2.1 技术预览", offline)
        self.assertIn("--public", offline)
        self.assertIn("Start-Camera.command", menu)
        self.assertIn("Start-Offline.command", menu)
        self.assertIn("qcs8550_ac204", matrix)
        self.assertIn("新流程等待 DSH 真机验收", matrix)
        server = (ROOT / "workbench/local-server.mjs").read_text()
        self.assertIn("values.public && targetTest", server)
        self.assertIn("工程材料未就绪；不会打开 9008 会话", server)
        self.assertIn("invalid journal scope", server)
        self.assertIn("没有由本工作台保存的回退历史", server)


if __name__ == "__main__":
    unittest.main()
