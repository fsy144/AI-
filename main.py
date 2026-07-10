from __future__ import annotations

import argparse
import shutil
import subprocess
import time
from pathlib import Path

from src.ai.client import AIClient
from src.config import load_settings
from src.knowledge.product_knowledge import ProductKnowledgeBase
from src.knowledge.rules import RuleBook
from src.logging_jsonl import JsonlLogger
from src.platforms import get_platform
from src.service.pipeline import ReplyPipeline
from src.training.train_role_model import train_role_model


ROOT = Path(__file__).resolve().parent


def build_pipeline() -> ReplyPipeline:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass

    settings = load_settings(ROOT / "config" / "settings.yaml")
    rules = RuleBook.from_yaml(ROOT / "knowledge" / "rules.yaml")
    product_knowledge = ProductKnowledgeBase.from_yaml(ROOT / "knowledge" / "products.yaml")
    ai_client = AIClient.from_env(settings.ai)
    logger = JsonlLogger(ROOT / "logs" / "replies.jsonl")
    return ReplyPipeline(
        settings=settings,
        rules=rules,
        ai_client=ai_client,
        logger=logger,
        product_knowledge=product_knowledge,
    )


def run_manual() -> None:
    pipeline = build_pipeline()
    print("手动测试模式：输入客户消息，程序会返回处理结果。输入 exit 退出。")
    while True:
        text = input("\n客户消息> ").strip()
        if text.lower() in {"exit", "quit", "q"}:
            break
        result = pipeline.reply(platform="manual", customer_text=text)
        print(f"动作: {result.action}")
        print(f"原因: {result.reason}")
        print(f"回复: {result.reply_text or '需要人工处理'}")


def run_desktop(platform_name: str, mode: str, once: bool) -> None:
    pipeline = build_pipeline()
    platform = get_platform(platform_name, pipeline.settings)
    interval = pipeline.settings.runtime.scan_interval_seconds
    last_processed_text = ""

    print(f"启动 {platform.display_name} 客服助手，模式：{mode}")
    print("请保持客服窗口打开，并让对应聊天界面处于可见状态。按 Ctrl+C 退出。")

    while True:
        if platform.switch_to_unread_conversation():
            print("检测到左侧未读消息，已切换到对应会话。")
            last_processed_text = ""
            pipeline.reset_conversation()
        customer_text = platform.read_current_conversation()
        if not customer_text.strip():
            reason = platform.last_read_error() or "截图区域内没有可识别文字"
            print(f"未发现需要回复的客户消息：{reason}")
            print("调试图：logs/last_chat_region.png 和 logs/last_chat_detected.png")
        elif customer_text.strip() == last_processed_text.strip():
            print("客户消息未变化，跳过重复处理。")
        else:
            print(f"最新客户消息：{customer_text[:120]}")
            product_id = platform.current_product_id()
            if product_id:
                print(f"当前识别产品：{pipeline.rules.product_name(product_id)}")
            result = pipeline.reply(
                platform=platform_name,
                customer_text=customer_text,
                product_id=product_id,
            )
            print(f"[{result.action}] {result.reason}")

            if result.reply_text:
                try:
                    platform.fill_reply(result.reply_text)
                    if mode == "auto" and result.action == "reply":
                        platform.send_reply()
                        print("已发送。")
                    elif mode == "assist":
                        print("已填入输入框，请人工确认后发送。")
                    last_processed_text = customer_text
                except RuntimeError as exc:
                    print(f"本轮未发送：{exc}")
            else:
                if mode == "auto" and result.action == "handoff":
                    try:
                        platform.handoff_to_human()
                        print("已自动选择转交原因并确认转交。")
                        last_processed_text = customer_text
                    except RuntimeError as exc:
                        print(f"自动转交失败：{exc}")
                else:
                    print("识别到需要转人工；辅助模式下未自动操作。")

        if once:
            break
        time.sleep(interval)


def inspect_messages(platform_name: str) -> None:
    pipeline = build_pipeline()
    platform = get_platform(platform_name, pipeline.settings)
    messages = platform.read_current_messages()
    if not messages:
        print(f"未识别到消息：{platform.last_read_error()}")
        return

    for index, message in enumerate(messages, start=1):
        print(f"{index}. {message.role} conf={message.confidence:.1f} bbox={message.bbox}")
        print(f"   {message.text}")


def capture_sample(platform_name: str, note: str) -> None:
    pipeline = build_pipeline()
    platform = get_platform(platform_name, pipeline.settings)
    path = platform.capture_training_sample(note=note)
    print(f"已保存训练样本：{path}")
    print("后续可以在 training_data/<platform>/labels.jsonl 里补充气泡框和角色标签。")


def train_model(platform_name: str) -> None:
    result = train_role_model(
        dataset_root=Path("training_data") / platform_name,
        output_path=Path("models") / "role_model.json",
    )
    print("角色分类模型已训练完成：models/role_model.json")
    print(result)


def check_ocr() -> None:
    pipeline = build_pipeline()
    command = pipeline.settings.ocr.tesseract_cmd or shutil.which("tesseract")
    if not command:
        print("未找到 Tesseract OCR 主程序。")
        print("请安装 Tesseract OCR，并在 config/settings.yaml 里填写 ocr.tesseract_cmd。")
        return

    print(f"Tesseract 路径: {command}")
    try:
        version = subprocess.run(
            [command, "--version"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        print(version.stdout.splitlines()[0] if version.stdout else "已找到 Tesseract。")

        langs = subprocess.run(
            [command, "--list-langs"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        available = set(langs.stdout.splitlines())
        missing = sorted({"chi_sim", "eng"} - available)
        if missing:
            print(f"缺少语言包: {', '.join(missing)}")
        else:
            print("中文和英文 OCR 语言包可用。")
    except Exception as exc:
        print(f"OCR 检查失败: {exc}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI 客服助手")
    parser.add_argument("--platform", default="xiaohongshu", choices=["xiaohongshu", "douyin", "taobao"])
    parser.add_argument("--mode", default="assist", choices=["assist", "auto"])
    parser.add_argument("--once", action="store_true", help="只执行一轮")
    parser.add_argument("--manual", action="store_true", help="手动输入客户消息测试规则库")
    parser.add_argument("--check-ocr", action="store_true", help="检查 Tesseract OCR 是否可用")
    parser.add_argument("--inspect-messages", action="store_true", help="打印当前聊天区识别出的消息、角色和坐标")
    parser.add_argument("--capture-sample", action="store_true", help="保存当前聊天区截图作为训练样本")
    parser.add_argument("--sample-note", default="", help="训练样本备注")
    parser.add_argument("--train-role-model", action="store_true", help="用已标注样本训练客户/客服左右分类规则")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.check_ocr:
        check_ocr()
    elif args.manual:
        run_manual()
    elif args.inspect_messages:
        inspect_messages(args.platform)
    elif args.capture_sample:
        capture_sample(args.platform, args.sample_note)
    elif args.train_role_model:
        train_model(args.platform)
    else:
        run_desktop(args.platform, args.mode, args.once)


if __name__ == "__main__":
    main()
