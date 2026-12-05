"""Quick diagnostic to snapshot the SeeSaw landing page."""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False, slow_mo=50)
        ctx  = await browser.new_context(viewport={'width': 1280, 'height': 900})
        page = await ctx.new_page()

        import os; from dotenv import load_dotenv; load_dotenv()
        email = os.getenv('SS_USER', '')
        pwd   = os.getenv('SS_PASS', '')

        print('Navigating to app.seesaw.me …')
        await page.goto('https://app.seesaw.me', wait_until='networkidle', timeout=60000)
        print(f'URL: {page.url}')

        await page.click('button:has-text("Family Member")')
        await page.wait_for_timeout(1500)
        print(f'URL after role click: {page.url}')

        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', pwd)
        await page.click('button:has-text("Family Member Sign In")')
        await page.wait_for_timeout(5000)
        print(f'URL after submit: {page.url}')

        elements = await page.evaluate('''() => {
            const result = [];
            const els = document.querySelectorAll('button, a, input, [role="button"]');
            for (const el of els) {
                const text = el.textContent?.trim().substring(0, 80);
                const type = el.tagName + (el.type ? '[' + el.type + ']' : '');
                const visible = el.offsetParent !== null || el.tagName === 'INPUT';
                if (text || el.type) result.push({ type, text, visible,
                    name: el.name, placeholder: el.placeholder,
                    href: el.href?.substring(0, 60) });
            }
            return result;
        }''')
        print('\nInteractive elements found:')
        for e in elements:
            href = (e.get('href') or '')[:40]
            ph   = e.get('placeholder') or ''
            txt  = (e.get('text') or '')[:50]
            print(f"  {e['type']:20s} | visible={e['visible']} | '{txt}' | ph='{ph}' | href='{href}'")

        # Take screenshot
        await page.screenshot(path='landing_page.png')
        print('\nScreenshot saved to landing_page.png')

        await page.wait_for_timeout(3000)
        await browser.close()

if __name__ == '__main__':
    asyncio.run(main())
