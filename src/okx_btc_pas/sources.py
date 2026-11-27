# скачивание четырёх источников: OKX (JSON), Банк России (XML),
# alternative.me (JSON), FRED (CSV)
# каждая функция возвращает записи по суткам, значения текстом как в ответе

import csv
import io
from datetime import date, datetime, timedelta, timezone
from xml.etree import ElementTree

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

OKX_URL = "https://www.okx.com/api/v5/market/history-candles"
CBR_URL = "https://www.cbr.ru/scripts/XML_dynamic.asp"
FNG_URL = "https://api.alternative.me/fng/"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

CBR_USD_CODE = "R01235"   # код доллара в справочнике Банка России
FRED_SERIES = "DFF"       # эффективная ставка по федеральным фондам


# сессия сама повторяет запрос до 3 раз при ответе 429 или 5xx
def make_session():
    retry = Retry(total=3, backoff_factor=1,
                  status_forcelist=[429, 500, 502, 503, 504])
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def date_to_ms(day):
    moment = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def ms_to_date(ms):
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).date()


# OKX отдаёт свечи страницами по 100 штук от новых к старым,
# идём назад до начальной даты
def fetch_okx(session, start, end):
    rows = []
    cursor = date_to_ms(end + timedelta(days=1))
    while True:
        response = session.get(OKX_URL, timeout=30, params={
            "instId": "BTC-USDT", "bar": "1Dutc",
            "after": cursor, "limit": 100,
        })
        response.raise_for_status()
        answer = response.json()
        if answer["code"] != "0":
            raise ValueError(f"OKX вернул ошибку: {answer.get('msg')}")
        page = answer["data"]
        if len(page) == 0:
            break

        # свеча: [время, open, high, low, close,
        #         vol, volCcy, volCcyQuote, confirm]
        for candle in page:
            day = ms_to_date(candle[0])
            is_closed = candle[8] == "1"   # незакрытые сутки не берём
            if start <= day <= end and is_closed:
                rows.append({
                    "candle_date": day,
                    "open": candle[1], "high": candle[2],
                    "low": candle[3], "close": candle[4],
                    "volume_btc": candle[5], "turnover_usdt": candle[7],
                })

        oldest = int(page[-1][0])
        if oldest <= date_to_ms(start):
            break
        if oldest >= cursor:
            raise ValueError("OKX: страницы не сдвигаются назад")
        cursor = oldest
    return rows


# курс ЦБ запрашиваем окнами по году
def fetch_cbr(session, start, end):
    rows = []
    window_start = start
    while window_start <= end:
        window_end = min(end, window_start + timedelta(days=364))
        response = session.get(CBR_URL, timeout=30, params={
            "date_req1": window_start.strftime("%d/%m/%Y"),
            "date_req2": window_end.strftime("%d/%m/%Y"),
            "VAL_NM_RQ": CBR_USD_CODE,
        })
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)

        # <Record Date="10.01.2018"><Nominal>1</Nominal>
        #     <Value>56,9286</Value></Record>
        for record in root.findall("Record"):
            rows.append({
                "rate_date": datetime.strptime(
                    record.get("Date"), "%d.%m.%Y").date(),
                "nominal": record.findtext("Nominal"),
                "value": record.findtext("Value"),
            })
        window_start = window_end + timedelta(days=1)
    return rows


# индекс страха и жадности, limit=0 отдаёт всю историю
def fetch_fear_greed(session, start, end):
    response = session.get(FNG_URL, timeout=60,
                           params={"limit": 0, "format": "json"})
    response.raise_for_status()
    rows = []
    for item in response.json()["data"]:
        stamp = int(item["timestamp"])
        day = datetime.fromtimestamp(stamp, timezone.utc).date()
        if start <= day <= end:
            rows.append({
                "index_date": day,
                "value": item.get("value"),
                "classification": item.get("value_classification"),
            })
    return rows


# ставка ФРС, CSV из двух столбцов: observation_date,DFF
def fetch_fed_rate(session, start, end):
    response = session.get(FRED_URL, timeout=60, params={
        "id": FRED_SERIES, "cosd": start.isoformat(), "coed": end.isoformat(),
    })
    response.raise_for_status()
    reader = csv.reader(io.StringIO(response.text))
    header = next(reader)
    if header[1] != FRED_SERIES:
        raise ValueError(f"FRED: неожиданный заголовок {header}")
    rows = []
    for line in reader:
        day = date.fromisoformat(line[0])
        if start <= day <= end:
            rows.append({"rate_date": day, "value": line[1]})
    return rows


# ручная проверка источников: python -m okx_btc_pas.sources
if __name__ == "__main__":
    session = make_session()
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    start = end - timedelta(days=6)
    print("Период:", start, "..", end)
    print("OKX:", fetch_okx(session, start, end)[:2])
    print("ЦБ:", fetch_cbr(session, start, end)[:2])
    print("Индекс:", fetch_fear_greed(session, start, end)[:2])
    print("ФРС:", fetch_fed_rate(session, start, end)[:2])
