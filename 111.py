# import pyautogui
# import time
#
# print("3秒后获取鼠标位置...")
# print("请把鼠标移到小红书的【纸飞机发送按钮】上，不要动！")
# time.sleep(5)
# pos = pyautogui.position()
# print(f"准确坐标：[{pos.x}, {pos.y}]")

# import pyautogui
# import time
#
# # 你的坐标
# INPUT_BOX = [807, 1050]
# SEND_BTN = [1313, 1153]
#
# print("5秒后测试点击输入框...")
# time.sleep(5)
#
# # 移动鼠标到输入框（你可以看到鼠标是不是真的移过去了！）
# pyautogui.moveTo(INPUT_BOX[0], INPUT_BOX[1], duration=1)
# print(f"鼠标已移到: {INPUT_BOX}")
# time.sleep(2)
#
# # 点击
# pyautogui.click()
# time.sleep(1)
#
# # 输入测试文字
# pyautogui.typewrite("测试文字")
#
#
# import pyperclip
# import pyautogui
# import time
# #
# # 测试文字
# test_text = "这是测试内容123"
#
# # 1. 复制到剪贴板
# pyperclip.copy(test_text)
# print(f"已复制到剪贴板: {test_text}")
#
# # 2. 验证剪贴板内容
# clipboard_content = pyperclip.paste()
# print(f"剪贴板实际内容: {clipboard_content}")
#
# # 3. 手动按 Ctrl+V 看看能不能粘贴出来
# print("3秒后自动粘贴...")
# time.sleep(3)
# pyautogui.hotkey("ctrl", "v")
import pyautogui
import time

print("=== 截图坐标获取工具 ===")
print("用法：")
print("1. 把鼠标移到区域【左上角】，等待3秒")
print("2. 记录 left, top 坐标")
print("3. 把鼠标移到区域【右下角】，等待3秒")
print("4. 记录 right, bottom 坐标")
print("5. 最终格式：[left, top, right, bottom]\n")

print("5秒后开始获取左上角坐标...")
time.sleep(5)
x1, y1 = pyautogui.position()
print(f"左上角坐标: left={x1}, top={y1}")

print("\n5秒后开始获取右下角坐标...")
time.sleep(5)
x2, y2 = pyautogui.position()
print(f"右下角坐标: right={x2}, bottom={y2}")

print(f"\n✅ 最终 regions 坐标: [{x1}, {y1}, {x2}, {y2}]")