"""
LinkedIn Easy Apply automation using Playwright + Stealth.
"""
import asyncio
import os
import random
from playwright.async_api import async_playwright

try:
    from playwright_stealth import stealth_async
    HAS_STEALTH = True
except ImportError:
    HAS_STEALTH = False

from automation.email_verifier import fetch_code_async


async def human_delay(min_ms=300, max_ms=900):
    await asyncio.sleep(random.uniform(min_ms / 1000, max_ms / 1000))


async def human_type(page, selector, text):
    await page.click(selector)
    await page.fill(selector, "")
    for char in text:
        await page.type(selector, char, delay=random.randint(40, 130))
    await human_delay(200, 400)


# ── Login ─────────────────────────────────────────────────────────────────────

async def linkedin_login(page, email: str, password: str,
                         email_imap_pass: str = "", imap_host: str = "",
                         imap_port: int = 993) -> dict:
    """Login to LinkedIn with email + password. Handles email verification automatically."""
    try:
        await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
        await human_delay(800, 1500)

        await human_type(page, "#username", email)
        await human_type(page, "#password", password)
        await human_delay(400, 800)

        await page.click('button[type="submit"]')
        await page.wait_for_load_state("networkidle", timeout=15000)
        await human_delay(1500, 2500)

        url = page.url

        # ── Verification code screen ──────────────────────────────────────
        if any(k in url for k in ["checkpoint", "challenge", "emailPin", "email-pin"]):
            pin_input = await page.query_selector(
                'input[name="pin"], input[id*="pin"], input[id*="code"], #email-pin-field'
            )
            if not pin_input:
                return {"success": False, "needs_verification": True,
                        "message": "LinkedIn pide verificación manual (captcha o teléfono)."}

            if not email_imap_pass:
                return {"success": False, "needs_verification": True,
                        "message": "LinkedIn pidió un código por email. Configura la contraseña IMAP en Credenciales para leerlo automáticamente."}

            print("[Login] Leyendo código del correo...")
            code = await fetch_code_async(email, email_imap_pass, imap_host, imap_port, timeout_seconds=90)

            if not code:
                return {"success": False, "needs_verification": True,
                        "message": "No llegó el código de verificación al correo en 90 segundos."}

            await pin_input.fill(code)
            await human_delay(500, 900)
            for sel in ['button[type="submit"]', 'button:has-text("Verificar")', 'button:has-text("Verify")']:
                try:
                    btn = page.locator(sel).first
                    if await btn.is_visible(timeout=2000):
                        await btn.click()
                        break
                except:
                    pass

            await page.wait_for_load_state("networkidle", timeout=15000)
            await human_delay(1000, 2000)

            if any(k in page.url for k in ["feed", "mynetwork", "jobs"]):
                return {"success": True, "message": f"✅ Login exitoso (código {code} ingresado automáticamente)"}

            return {"success": False, "needs_verification": True,
                    "message": f"Código ingresado ({code}) pero LinkedIn sigue pidiendo verificación."}

        # ── Logged in ─────────────────────────────────────────────────────
        if any(k in url for k in ["feed", "mynetwork", "jobs"]):
            return {"success": True, "message": "✅ Login exitoso"}

        error_el = await page.query_selector('.form__input--error, [data-test-id="error-message"]')
        if error_el:
            return {"success": False, "message": (await error_el.inner_text()).strip()}

        return {"success": True, "message": "✅ Login exitoso"}

    except Exception as e:
        return {"success": False, "message": f"Error al hacer login: {str(e)}"}


# ── Form helpers ──────────────────────────────────────────────────────────────

async def fill_text_field(page, field, user_profile: dict):
    label_el = await field.query_selector("label")
    label = (await label_el.inner_text()).lower().strip() if label_el else ""
    input_el = await field.query_selector("input[type=text], input[type=email], input[type=tel], textarea")
    if not input_el:
        return
    current = await input_el.get_attribute("value") or ""
    if current.strip():
        return
    mappings = {
        "teléfono": "phone", "phone": "phone",
        "ciudad": "city", "city": "city",
        "nombre": "name", "name": "name",
        "salario": "salary_expectation", "salary": "salary_expectation",
        "años de experiencia": "years_experience", "years of experience": "years_experience",
        "linkedin": "linkedin_url",
    }
    for key, field_name in mappings.items():
        if key in label and user_profile.get(field_name):
            await input_el.fill(str(user_profile[field_name]))
            await human_delay(100, 300)
            return


async def handle_select_or_radio(page, container, user_profile: dict):
    select_el = await container.query_selector("select")
    if select_el:
        options = await select_el.query_selector_all("option")
        for opt in options[1:]:
            text = (await opt.inner_text()).lower()
            if any(k in text for k in ["sí", "si", "yes", "aplica"]):
                await select_el.select_option(value=await opt.get_attribute("value"))
                return
        if len(options) > 1:
            await select_el.select_option(index=1)
        return
    radios = await container.query_selector_all('input[type="radio"]')
    if radios:
        for radio in radios:
            rid = await radio.get_attribute("id")
            lbl = await container.query_selector(f'label[for="{rid}"]')
            text = (await lbl.inner_text()).lower() if lbl else ""
            if any(k in text for k in ["sí", "si", "yes"]):
                await radio.click()
                return
        await radios[0].click()


# ── Main apply function ───────────────────────────────────────────────────────

async def apply_linkedin_easy_apply(
    job_url: str,
    cv_path: str,
    cover_letter: str,
    linkedin_email: str,
    linkedin_password: str,
    user_profile: dict = None,
    headless: bool = False,
    session_cookies: list = None,
) -> dict:
    if not linkedin_email or not linkedin_password:
        return {"success": False, "message": "Configura tus credenciales de LinkedIn en Credenciales"}
    if not cv_path or not os.path.exists(cv_path):
        return {"success": False, "message": "No se encontró el CV. Sube tu hoja de vida primero."}

    if user_profile is None:
        user_profile = {}

    result = {"success": False, "message": "", "cookies": []}

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="es-CO",
        )
        page = await context.new_page()

        if HAS_STEALTH:
            await stealth_async(page)

        # Restore session
        if session_cookies:
            await context.add_cookies(session_cookies)
            await page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")
            await human_delay(1000, 2000)
            if "feed" not in page.url:
                session_cookies = None

        if not session_cookies:
            login_result = await linkedin_login(
                page, linkedin_email, linkedin_password,
                email_imap_pass=user_profile.get("email_imap_pass", ""),
                imap_host=user_profile.get("imap_host", ""),
                imap_port=int(user_profile.get("imap_port", 993)),
            )
            if not login_result["success"]:
                result.update(login_result)
                await browser.close()
                return result

        result["cookies"] = await context.cookies()

        # Navigate to job
        await page.goto(job_url, wait_until="domcontentloaded")
        await human_delay(1500, 3000)

        # Find Easy Apply button
        easy_apply_btn = None
        for sel in [
            'button:has-text("Solicitud sencilla")',
            'button:has-text("Easy Apply")',
            '.jobs-apply-button',
        ]:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=3000):
                    easy_apply_btn = btn
                    break
            except:
                continue

        if not easy_apply_btn:
            result["message"] = "Este trabajo no tiene Easy Apply o ya aplicaste"
            await browser.close()
            return result

        await easy_apply_btn.click()
        await human_delay(1000, 2000)

        # Multi-step form
        for step in range(10):
            await human_delay(800, 1500)

            # Upload CV
            for fi in await page.query_selector_all('input[type="file"]'):
                await fi.set_input_files(cv_path)
                await human_delay(500, 1000)

            # Fill fields
            for group in await page.query_selector_all(
                '.jobs-easy-apply-form-section__grouping, .fb-form-element, .jobs-easy-apply-form-element'
            ):
                await fill_text_field(page, group, user_profile)
                await handle_select_or_radio(page, group, user_profile)

            # Cover letter
            if cover_letter:
                for sel in ['textarea[id*="cover"]', 'textarea[name*="cover"]']:
                    try:
                        ta = page.locator(sel).first
                        if await ta.is_visible(timeout=1000):
                            await ta.fill(cover_letter)
                            break
                    except:
                        pass

            # Detect buttons
            submit_btn = next_btn = review_btn = None
            for sel, kind in [
                ('button:has-text("Enviar solicitud")', 'submit'),
                ('button:has-text("Submit application")', 'submit'),
                ('button:has-text("Revisar")', 'review'),
                ('button:has-text("Review")', 'review'),
                ('button:has-text("Siguiente")', 'next'),
                ('button:has-text("Next")', 'next'),
            ]:
                try:
                    btn = page.locator(sel).last
                    if await btn.is_visible(timeout=1000):
                        if kind == 'submit':
                            submit_btn = btn; break
                        elif kind == 'review' and not review_btn:
                            review_btn = btn
                        elif kind == 'next' and not next_btn:
                            next_btn = btn
                except:
                    pass

            if submit_btn:
                await submit_btn.click()
                await human_delay(1000, 2000)
                try:
                    done = page.locator('button:has-text("Listo"), button:has-text("Done")').first
                    if await done.is_visible(timeout=3000):
                        await done.click()
                except:
                    pass
                result["success"] = True
                result["message"] = "✅ Solicitud enviada exitosamente"
                break
            elif review_btn:
                await review_btn.click()
            elif next_btn:
                await next_btn.click()
            else:
                result["message"] = "No se pudo completar el formulario automáticamente"
                break

        await human_delay(1000, 2000)
        await browser.close()

    return result


# ── Batch apply ───────────────────────────────────────────────────────────────

async def batch_auto_apply(
    jobs: list,
    cv_path: str,
    cover_letter: str,
    linkedin_email: str,
    linkedin_password: str,
    user_profile: dict,
    on_progress=None,
    delay_between: float = 45.0,
) -> list:
    results = []
    session_cookies = None

    for i, job in enumerate(jobs):
        if on_progress:
            on_progress(f"Aplicando {i+1}/{len(jobs)}: {job['title']} @ {job['company']}")

        result = await apply_linkedin_easy_apply(
            job_url=job["url"],
            cv_path=cv_path,
            cover_letter=cover_letter,
            linkedin_email=linkedin_email,
            linkedin_password=linkedin_password,
            user_profile=user_profile,
            headless=True,
            session_cookies=session_cookies,
        )

        if result.get("cookies"):
            session_cookies = result["cookies"]

        results.append({"job": job, **result})

        if on_progress:
            icon = "✅" if result["success"] else "❌"
            on_progress(f"{icon} {job['title']}: {result['message']}")

        if i < len(jobs) - 1:
            wait = delay_between + random.uniform(-10, 20)
            if on_progress:
                on_progress(f"⏳ Esperando {int(wait)}s antes de la siguiente...")
            await asyncio.sleep(wait)

    return results
