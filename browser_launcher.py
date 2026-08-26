"""
浏览器登录启动器 - 作为子进程运行
启动浏览器打开指定平台的创作者平台，等待用户登录
用法: python browser_launcher.py <profile_dir> <login_url>
"""
import asyncio
import sys
from pathlib import Path
from playwright.async_api import async_playwright


async def main():
    if len(sys.argv) < 3:
        print("Usage: python browser_launcher.py <profile_dir> <login_url>")
        sys.exit(1)

    profile_dir = sys.argv[1]
    login_url = sys.argv[2]

    print(f"启动浏览器...")
    print(f"  Profile: {profile_dir}")
    print(f"  URL: {login_url}")

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            channel='chrome',
            headless=False,
            slow_mo=100,
            viewport={'width': 1280, 'height': 800},
        )

        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(login_url, timeout=30000)

        print("✓ 浏览器已打开，请扫码登录...")
        print("  登录完成后，回到工作台点击'确认绑定'按钮")
        print("  浏览器将保持运行，等待确认...")

        # 保持浏览器运行，直到外部进程结束它
        # 或者用户手动关闭
        try:
            while True:
                await asyncio.sleep(10)
                # 检查页面是否还在
                if len(context.pages) == 0:
                    print("浏览器已被用户关闭")
                    break
        except KeyboardInterrupt:
            print("收到退出信号")
        finally:
            print("保存登录态并退出...")
            await context.close()


if __name__ == '__main__':
    asyncio.run(main())
