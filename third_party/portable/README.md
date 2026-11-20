# 便携版许可证文本（构建输入）

`tools/build-portable.py` 在构建便携候选时把本目录中的文本复制到产物的
`PORTABLE-LICENSES/`（树内）并在 `THIRD_PARTY_PORTABLE.md` 中记录来源。
只包含许可证文本，不含任何二进制；二进制均从 `--runtime-dir` 读取。

| 文件 | 上游 | 本地文本来源 | 取用日期 |
| --- | --- | --- | --- |
| `NODE-LICENSE.txt` | Node.js v22.22.0（MIT + 捆绑依赖声明） | 旧零安装 runtime 的 `runtime/node/LICENSE` | 2026-11-20 |
| `PYTHON-PSF-2.0.txt` | CPython 3.12 / python-build-standalone（PSF-2.0） | 构建机 Homebrew `python@3.12 3.12.13_2` 的 `LICENSE` | 2026-11-20 |
| `LIBUSB-LGPL-2.1.txt` | libusb（LGPL-2.1-or-later） | 构建机 Homebrew `libusb 1.0.30` 的 `COPYING` | 2026-11-20 |
| `EDL-GPL-3.0-OR-LATER.txt` | bkerler/edl（GPL-3.0-or-later） | 本机 `action_reverse/action5/tools/edl_env/edl/LICENSE` | 2026-11-20 |
| `PYUSB-BSD-3-CLAUSE.txt` | PyUSB 1.3.1（BSD-3-Clause） | 旧 runtime 的 `pyusb-1.3.1.dist-info/LICENSE` | 2026-11-20 |
| `ANDROID-PLATFORM-TOOLS-NOTICE.txt` | Android SDK Platform-Tools（Apache-2.0 + NOTICE） | 构建机 Homebrew Caskroom `android-platform-tools 37.0.1` 的 `NOTICE.txt` | 2026-11-20 |

没有联网下载；以上文件都是本机已有副本的逐字节拷贝。pyusb/pyserial/colorama/
docopt/pycryptodome 的许可证文本随 `runtime/site-packages` 的 dist-info 一起分发。
