from playwright.sync_api import sync_playwright, expect

FRONTEND_URL = "http://localhost:5173"
AUTHOR_EMAIL = "autor5@correo.com"
AUTHOR_PASSWORD = "Password123!"  # <-- Pon la contraseña real de autor5@correo.com


def run_tests():
    with sync_playwright() as p:
        # headless=False abre la ventana del navegador para que puedas ver la prueba en vivo
        browser = p.chromium.launch(headless=False, slow_mo=300)
        page = browser.new_page()

        # ======================================================================
        # PRUEBA 1 (Tarea #19): Recuperación de contraseña y montaje de reCAPTCHA
        # ======================================================================
        page.goto(f"{FRONTEND_URL}/forgot-password")
        email_input = page.locator("input[type='email']")
        expect(email_input).to_be_visible()

        captcha_iframe = page.locator("iframe[title*='reCAPTCHA']")
        expect(captcha_iframe).to_be_attached()
        print("✔ Prueba 1 OK: /forgot-password y reCAPTCHA cargados correctamente.")

        # ======================================================================
        # PRUEBA 2 (Tareas #51 y #42): Roles en Dashboard + Eventos Tabla/Calendario
        # ======================================================================
        page.goto(f"{FRONTEND_URL}/login")
        page.locator("input[type='email']").fill(AUTHOR_EMAIL)
        page.locator("input[type='password']").fill(AUTHOR_PASSWORD)
        page.locator("button[type='submit']").click()

        page.wait_for_url(lambda url: "/login" not in url)
        page.goto(f"{FRONTEND_URL}/home")

        header_h1 = page.locator(".app-content-header h1")
        expect(header_h1).to_contain_text("Dashboard General")

        # Verifica que el rol AUTHOR NO tenga acceso al botón 'Panel Jurado'
        expect(page.get_by_role("button", name="Panel Jurado")).to_have_count(0)

        # Navega a Eventos (/event) y alterna entre Calendario y Tabla
        page.goto(f"{FRONTEND_URL}/event")
        page.locator("button:has-text('Calendario'), button:has-text('Calendar')").click()
        expect(page.locator(".card table.table-bordered")).to_be_visible()

        page.locator("button:has-text('Tabla'), button:has-text('Table')").click()
        print("✔ Prueba 2 OK: Control de roles en Dashboard y vistas de Eventos verificadas.")

        browser.close()


if __name__ == "__main__":
    run_tests()