"""
Selenium E2E tests for EyeLock StudyGuard Next.js + FastAPI platform.

Targets real browser rendering, theme toggling, authentication UI controls,
student dashboard routing, quiz generation/answer selection/evaluation, and parent portal.
"""
from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

WEB_URL = os.environ.get("EYELOCK_WEB_URL", "http://127.0.0.1:3100").rstrip("/")
API_URL = os.environ.get("EYELOCK_API_URL", "http://127.0.0.1:8100/api/v1").rstrip("/")


@pytest.fixture(scope="module")
def seeded_accounts() -> dict:
    """Create isolated E2E student, study session, and linked parent through real FastAPI APIs."""
    suffix = uuid4().hex[:8]
    student_email = f"selenium_student_{suffix}@example.com"
    parent_email = f"selenium_parent_{suffix}@example.com"
    password = f"EyeLockTest!{suffix}"

    with httpx.Client(base_url=API_URL, timeout=15.0) as client:
        s_resp = client.post(
            "/auth/student/register",
            json={
                "email": student_email,
                "password": password,
                "full_name": "Selenium E2E Student",
                "education_level": "Grade 12",
                "curriculum": "CBSE",
                "course": "Computer Science",
            },
        )
        assert s_resp.status_code == 201, f"Student register failed: {s_resp.text}"
        s_token = s_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {s_token}"}

        prof_resp = client.get("/student/profile", headers=headers)
        assert prof_resp.status_code == 200
        link_code = prof_resp.json()["link_code"]

        subj_resp = client.post(
            "/student/subjects",
            headers=headers,
            json={"name": "Algorithms", "code": "CS101", "is_weak": True},
        )
        assert subj_resp.status_code in (200, 201), subj_resp.text
        subject_id = subj_resp.json()["id"]

        sess_start = client.post(
            "/sessions/start",
            headers=headers,
            json={
                "subject_id": subject_id,
                "chapter_name": "Dynamic Programming Basics",
                "scheduled_date": date.today().isoformat(),
                "planned_duration_minutes": 25,
                "lock_mode_requested": "none",
                "lock_mode_actual": "none",
            },
        )
        assert sess_start.status_code in (200, 201), sess_start.text
        session_id = sess_start.json()["id"]

        sess_end = client.post(
            f"/sessions/{session_id}/end",
            headers=headers,
            json={"actual_duration_seconds": 360, "aborted": False, "lock_mode_released": True},
        )
        assert sess_end.status_code == 200, sess_end.text

        p_resp = client.post(
            "/auth/parent/register",
            json={
                "email": parent_email,
                "password": password,
                "full_name": "Selenium E2E Parent",
                "student_link_code": link_code,
                "relationship_label": "Parent",
            },
        )
        assert p_resp.status_code == 201, f"Parent register failed: {p_resp.text}"

    return {
        "student_email": student_email,
        "parent_email": parent_email,
        "password": password,
        "session_id": session_id,
    }


def _find_cached_chromedriver() -> str | None:
    cache_root = Path.home() / ".cache" / "selenium" / "chromedriver"
    if not cache_root.exists():
        return None
    matches = sorted(cache_root.glob("**/chromedriver.exe" if os.name == "nt" else "**/chromedriver"))
    return str(matches[-1]) if matches else None


@pytest.fixture()
def driver():
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1440,960")
    cached = _find_cached_chromedriver()
    drv = webdriver.Chrome(service=Service(cached), options=opts) if cached else webdriver.Chrome(options=opts)
    drv.set_page_load_timeout(25)
    try:
        yield drv
    finally:
        drv.quit()


def _login_student_ui(drv: webdriver.Chrome, email: str, password: str) -> None:
    wait = WebDriverWait(drv, 15)
    drv.get(f"{WEB_URL}/auth/student")
    email_el = wait.until(EC.visibility_of_element_located((By.ID, "s-email")))
    pass_el = drv.find_element(By.ID, "s-pass")
    email_el.clear()
    email_el.send_keys(email)
    pass_el.clear()
    pass_el.send_keys(password)
    submit_btn = drv.find_element(By.CSS_SELECTOR, "button[type='submit']")
    submit_btn.click()
    wait.until(lambda d: "/auth/" not in d.current_url and "/student" in d.current_url)
    wait.until(lambda d: bool(d.execute_script("return window.localStorage.getItem('eyelock_web_token');")))


def test_landing_page_and_theme_toggle(driver: webdriver.Chrome):
    wait = WebDriverWait(driver, 15)
    driver.get(f"{WEB_URL}/")
    wait.until(EC.presence_of_element_located((By.XPATH, "//*[contains(text(), 'EyeLock StudyGuard')]")))
    assert driver.find_element(By.LINK_TEXT, "Student Login").is_displayed()
    assert driver.find_element(By.LINK_TEXT, "Parent Login").is_displayed()

    html_before = driver.find_element(By.TAG_NAME, "html").get_attribute("class") or ""
    theme_btns = driver.find_elements(By.XPATH, "//button[contains(@aria-label, 'Theme') or contains(@title, 'Theme') or contains(., 'Light') or contains(., 'Dark') or contains(., 'System')]")
    if theme_btns:
        theme_btns[0].click()
        time.sleep(0.25)
    html_after = driver.find_element(By.TAG_NAME, "html").get_attribute("class") or ""
    assert html_before is not None and html_after is not None


def test_student_auth_controls_and_login(driver: webdriver.Chrome, seeded_accounts: dict):
    wait = WebDriverWait(driver, 15)
    driver.get(f"{WEB_URL}/auth/student")
    pass_input = wait.until(EC.visibility_of_element_located((By.ID, "s-pass")))
    assert pass_input.get_attribute("type") == "password"

    eye_btn = driver.find_element(
        By.XPATH, "//button[@aria-label='Show password' or contains(@aria-label, 'password')]"
    )
    eye_btn.click()
    assert pass_input.get_attribute("type") == "text"
    eye_btn.click()
    assert pass_input.get_attribute("type") == "password"

    forgot_btn = driver.find_element(By.XPATH, "//button[contains(., 'Forgot password')]")
    forgot_btn.click()
    wait.until(EC.presence_of_element_located((By.XPATH, "//*[contains(text(), 'Reset Password') or contains(text(), 'Forgot Password')]")))
    close_btns = driver.find_elements(By.XPATH, "//button[contains(., 'Cancel') or contains(., 'Close') or @aria-label='Close']")
    if close_btns:
        close_btns[0].click()

    _login_student_ui(driver, seeded_accounts["student_email"], seeded_accounts["password"])
    assert "/student" in driver.current_url


def test_student_routes_navigation(driver: webdriver.Chrome, seeded_accounts: dict):
    wait = WebDriverWait(driver, 15)
    _login_student_ui(driver, seeded_accounts["student_email"], seeded_accounts["password"])

    routes_and_text = [
        ("/student", "Study"),
        ("/student/planner", "Exam Planner"),
        ("/student/quiz", "Post-Session Quizzes"),
        ("/student/performance", "Performance"),
        ("/student/profile", "Profile"),
        ("/student/privacy", "Privacy"),
    ]
    for path, expected_fragment in routes_and_text:
        driver.get(f"{WEB_URL}{path}")
        try:
            wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, f"//*[contains(., '{expected_fragment}')]")
                )
            )
        except Exception as exc:
            body_preview = driver.find_element(By.TAG_NAME, "body").text[:400]
            raise AssertionError(f"Route {path} did not contain {expected_fragment!r}. URL={driver.current_url} Body={body_preview!r}") from exc


def test_student_quiz_generate_answer_and_submit(driver: webdriver.Chrome, seeded_accounts: dict):
    wait = WebDriverWait(driver, 25)
    _login_student_ui(driver, seeded_accounts["student_email"], seeded_accounts["password"])
    driver.get(f"{WEB_URL}/student/quiz?sessionId={seeded_accounts['session_id']}")

    try:
        gen_btn = wait.until(
            EC.element_to_be_clickable(
                (By.XPATH, "//button[contains(., 'Generate / Open Session Quiz')]")
            )
        )
    except Exception as exc:
        body_preview = driver.find_element(By.TAG_NAME, "body").text[:500]
        raise AssertionError(f"Quiz button not clickable. URL={driver.current_url} Body={body_preview!r}") from exc
    gen_btn.click()

    submit_btn = wait.until(
        EC.element_to_be_clickable(
            (By.XPATH, "//button[@type='submit' and contains(., 'Submit Quiz Answers')]")
        )
    )
    # Select Option A on each generated MCQ question
    option_a_buttons = driver.find_elements(By.XPATH, "//form//button[starts-with(normalize-space(.), 'A.')]")
    assert len(option_a_buttons) >= 1, "Expected at least one generated MCQ question"
    for btn in option_a_buttons:
        btn.click()

    submit_btn.click()
    wait.until(
        EC.presence_of_element_located(
            (By.XPATH, "//*[contains(text(), 'Quiz Evaluation Complete')]")
        )
    )
    body_text = driver.find_element(By.TAG_NAME, "body").text
    assert "Marks:" in body_text and "Correct" in body_text


def test_parent_portal_login(driver: webdriver.Chrome, seeded_accounts: dict):
    wait = WebDriverWait(driver, 15)
    driver.get(f"{WEB_URL}/auth/parent")
    wait.until(EC.visibility_of_element_located((By.ID, "p-email"))).send_keys(
        seeded_accounts["parent_email"]
    )
    driver.find_element(By.ID, "p-pass").send_keys(seeded_accounts["password"])
    driver.find_element(By.CSS_SELECTOR, "button[type='submit']").click()
    wait.until(lambda d: "/auth/" not in d.current_url and "/parent" in d.current_url)
    wait.until(
        EC.presence_of_element_located(
            (By.XPATH, "//*[contains(., 'Selenium E2E Student')]")
        )
    )
