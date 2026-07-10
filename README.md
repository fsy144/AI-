# AI 客服助手

这是一个面向小红书、抖音、淘宝客服工作的 Python 桌面助手。当前版本落地的是“规则库 + AI 混合客服”方案：

- 优先匹配本地规则库，常见问题直接回复固定话术。
- 未命中规则时调用 AI 生成回复。
- 退款、投诉、医疗功效、价格承诺等高风险问题自动转人工。
- 小红书适配器已提供默认坐标区域。
- 抖音和淘宝适配器已预留位置，后续只需要补充各自窗口坐标。

## 安装

建议使用 Python 3.10 或更高版本。本机当前可用命令是 `py`。

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
```

如果需要 OCR 识别屏幕文字，请另外安装 Tesseract OCR，并在 `config/settings.yaml` 中填写 `tesseract_cmd` 路径。

Windows 常见路径示例：

```yaml
ocr:
  enabled: true
  language: chi_sim+eng
  tesseract_cmd: "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
```

检查 OCR 是否可用：

```powershell
py main.py --check-ocr
```

## 配置 AI

复制环境变量示例：

```powershell
Copy-Item .env.example .env
```

编辑 `.env`：

```text
OPENAI_API_KEY=你的 API Key
OPENAI_MODEL=gpt-4.1-mini
```

没有 API Key 也可以运行，程序会只使用规则库，未命中时提示转人工。

## 运行

先建议用辅助模式：

```powershell
py main.py --platform xiaohongshu --mode assist
```

辅助模式会识别当前会话，生成回复并粘贴到输入框，但不会自动点击发送。

如果提示“未识别到会话内容”，程序会把当前截取到的聊天区域保存到 `logs/last_chat_region.png`。先打开这张图确认有没有截到聊天文字；如果截到了但仍然识别不到，通常是 Tesseract 或中文语言包没有安装好。

查看当前聊天区识别结果，包括客户/客服角色、坐标和置信度：

```powershell
py main.py --platform xiaohongshu --inspect-messages
```

程序会额外生成 `logs/last_chat_detected.png`，绿色框代表客户消息，蓝色框代表客服消息。

保存训练样本：

```powershell
py main.py --platform xiaohongshu --capture-sample --sample-note "小红书正常会话"
```

样本会保存到 `training_data/xiaohongshu/`。后续如果要训练自己的气泡检测/角色分类模型，可以基于这些截图继续标注。

轻量训练客户/客服角色分类规则：

```powershell
py main.py --platform xiaohongshu --train-role-model
```

标注格式写在 `training_data/xiaohongshu/labels.jsonl` 的 `labels` 字段中，例如：

```json
{"bbox":[20,40,180,90],"role":"customer"}
```

训练完成后会生成 `models/role_model.json`，运行时会自动读取它。

自动发送模式：

```powershell
py main.py --platform xiaohongshu --mode auto
```

自动模式仍会遵守转人工规则。高风险消息不会发送，而是通过按钮图片识别依次查找并点击转交按钮、原因下拉框、原因选项和确认转交按钮。按钮模板统一放在 `assets/xiaohongshu/handoff/`，具体文件名和截图要求见该目录中的 `README.md`。

手动测试规则库：

```powershell
py main.py --manual
```

## 当前文件说明

- `main.py`：程序入口。
- `config/settings.yaml`：屏幕区域、OCR、发送方式等配置。
- `knowledge/rules.yaml`：客服规则库和敏感转人工规则。
- `assets/xiaohongshu/products/`：小红书9种产品链接截图模板。
- `src/service/pipeline.py`：规则匹配、AI 兜底、风险判断主流程。
- `src/platforms/xiaohongshu.py`：小红书界面操作。
- `src/platforms/douyin.py`：抖音预留适配器。
- `src/platforms/taobao.py`：淘宝预留适配器。
- `logs/replies.jsonl`：运行后自动生成的回复日志。

## 后续落地建议

第一步先用 `--manual` 把话术库调顺。第二步用小红书 `assist` 模式确认 OCR 区域和粘贴位置。第三步再开启 `auto` 模式。抖音和淘宝需要截对应客服窗口图后，补充 `config/settings.yaml` 里的坐标区域即可。
