"""Outside watcher for cloud-003 (hoster.kz). Runs from GitHub Actions every ~5 min.
Catches what the server's own monitor cannot report:
  server  - no project answers from the internet (server off / hung / blocked by hoster / network)
  monitor - server answers, but /opt/supabase/monitor.py heartbeat is older than 10 min (cron or monitor broken)
Alerts go to the same WhatsApp group via Green API: once, a reminder every 3 h, and a recovery message.
Every alert also goes to Telegram (TG_TOKEN, TG_CHAT). If neither channel delivers, the run fails -> GitHub e-mails the repo owner (second channel).
Config (repository secrets): TARGETS (one URL per line), HEARTBEAT_URL, GREEN_ID, GREEN_TOKEN, ALERT_CHAT.
State: state/state.json, carried between runs by actions/cache.
"""
import json, os, sys, time, urllib.request, urllib.error

HOST = "cloud-003 (hoster.kz)"
STATE = "state/state.json"
HEARTBEAT_STALE, REMIND = 600, 3 * 3600


def get(url, timeout=20):
    """(status, body); status 0 = no HTTP answer at all."""
    req = urllib.request.Request(url, headers={"User-Agent": "esepte-uptime"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(4096)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return 0, b""


def reachable(targets):
    """True if at least one target gives any HTTP answer; retried after 30 s before declaring the server down."""
    for attempt in range(2):
        if any(0 < get(u)[0] < 500 for u in targets):
            return True
        if attempt == 0:
            time.sleep(30)
    return False


def heartbeat_age(url):
    status, body = get(url)
    try:
        return time.time() - json.loads(body)["ts"] if status == 200 else None
    except Exception:
        return None


def dur(sec):
    m = int(sec // 60)
    return f"{max(m, 1)} мин" if m < 60 else f"{m // 60} ч {m % 60} мин" if m < 1440 else f"{m // 1440} дн {m % 1440 // 60} ч"


def send_tg(text):
    if not os.environ.get("TG_TOKEN") or not os.environ.get("TG_CHAT"):
        return False
    body = json.dumps({"chat_id": os.environ["TG_CHAT"], "text": text}).encode()
    for _ in range(2):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", data=body,
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=20).read()
            return True
        except Exception as ex:
            print("telegram failed:", type(ex).__name__)
            time.sleep(3)
    return False


def send(text):
    url = f"https://api.green-api.com/waInstance{os.environ['GREEN_ID']}/sendMessage/{os.environ['GREEN_TOKEN']}"
    body = json.dumps({"chatId": os.environ["ALERT_CHAT"], "message": text}).encode()
    for _ in range(3):
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=30).read()
            return True
        except Exception as ex:
            print("send failed:", type(ex).__name__)
            time.sleep(5)
    return False


def main():
    if os.environ.get("TEST") == "true":
        print("whatsapp:", send(f"🧪 {HOST}: тест внешнего наблюдателя (GitHub) — WhatsApp."),
              "telegram:", send_tg(f"🧪 {HOST}: тест внешнего наблюдателя (GitHub) — Telegram."))
        return
    now = time.time()
    try:
        s = json.load(open(STATE))
    except Exception:
        s = {}
    targets = [t.strip() for t in os.environ["TARGETS"].splitlines() if t.strip()]
    problems = {}
    if not reachable(targets):
        problems["server"] = ("🚨 {h}: сервер НЕДОСТУПЕН из интернета — не отвечает ни один проект (проверка снаружи).\n"
                              "Причины: сервер выключен или завис, hoster.kz заблокировал, проблемы сети.\n"
                              "Проверить: личный кабинет hoster.kz, подключиться по SSH.")
    else:
        age = heartbeat_age(os.environ["HEARTBEAT_URL"])
        if age is None or age > HEARTBEAT_STALE:
            problems["monitor"] = ("⚠️ {h}: сервер работает, но внутренний мониторинг не отмечается"
                                   + (f" уже {dur(age)}" if age else "")
                                   + " — тревоги с сервера сейчас НЕ приходят.\n"
                                     "Проверить: /etc/cron.d/svc-monitor и /var/log/svc-monitor.err")
    recovered = {"server": "✅ {h}: сервер снова доступен из интернета (был недоступен {d}).",
                 "monitor": "✅ {h}: внутренний мониторинг снова работает (молчал {d})."}
    msgs, active = [], s.get("active", {})
    for key, text in problems.items():
        if key not in active:
            active[key] = {"since": now, "reminded": now}
            msgs.append(text.format(h=HOST))
        elif now - active[key]["reminded"] >= REMIND:
            active[key]["reminded"] = now
            msgs.append(f"(всё ещё, {dur(now - active[key]['since'])}) " + text.format(h=HOST))
    for key in list(active):
        if key not in problems:
            msgs.append(recovered[key].format(h=HOST, d=dur(now - active.pop(key)["since"])))
    s["active"], s["last_run"] = active, now
    os.makedirs("state", exist_ok=True)
    json.dump(s, open(STATE, "w"))
    print("problems:", list(problems) or "none")
    failed = [m for m in msgs if not (send(m) | send_tg(m))]  # both channels, always
    if failed:  # neither WhatsApp nor Telegram delivered -> fail the run so GitHub e-mails the owner
        print("NOT DELIVERED:\n" + "\n\n".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
