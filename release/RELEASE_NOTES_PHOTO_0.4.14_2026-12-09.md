# photo-enhance 0.4.14

日期：2026-12-09

## 范围

- L 16:9 + 2x + JPEG+RAW：DNG CFA 从 8000×4512 裁到 4000×2256（窗口 2000,1128）。
- L 16:9 1x、L 4:3 全部、1:1/2.39:1 的 DNG 保持原厂全幅。
- JPG 仍为 4000×2256 2x；DNG 的 DigitalZoomRatio=2、35mm=24。
- DNG 内嵌 JPEG 预览仍沿用原厂预览；RAW 有效区域已裁切。

## 包

- id：photo-enhance
- version：0.4.14
- profile：ac204-b4deabe-5.15.123-ab602
- requires：foundation >=0.4.1,<0.5.0
- archive：a5-photo-enhance-0.4.14-ac204-b4deabe-5.15.123-ab602.tar.gz
- SHA-256：db03149c5c0d68d12a97df58bb3d327b5b5b16bb5131e54ce492228ad2537780
- 签名：capability Ed25519，workbench/capability-release-public.pem
- 包布局：保持原 PHOTO 20 文件；DNG 裁切逻辑并入 encode_frame.py，不新增包内文件，兼容 Workbench 0.5.2。

## 发布路径

- GitHub：ext-photo-enhance-v0.4.14
- Cloudflare：/action_enhance/extensions/photo-enhance/0.4.14/
- Catalog：GitHub latest catalog + Cloudflare catalog/v1 + raw fallback

## 验证

- 实验机 A535E1B8：L16:9 2x+JPEG+RAW 实拍，DNG 4000×2256，ActiveArea/DefaultCropSize/StripByteCounts/DigitalZoom/35mm 均正确；metadata.log DNG_CROP_2X result=0。
- 小米 14 + 另一台 Action：Workbench 0.5.2 在线检查到 0.4.14，cloud/import 成功，plan/apply committed，installed photo-enhance=0.4.14。
- 回执见 action5_enhance/release/evidence/2026-12-09_dng_2x/RESULT.md。
