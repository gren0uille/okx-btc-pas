# тестовая база SQLite в памяти, схемы слоёв через ATTACH
# FakeSession отвечает как настоящие источники, данные придуманы по дате

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event

from okx_btc_pas.db import LAYERS, create_tables


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach_layers(connection, record):
        for layer in LAYERS:
            connection.execute(f"ATTACH DATABASE ':memory:' AS {layer}")

    create_tables(engine)
    yield engine
    engine.dispose()


def yesterday():
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def utc_seconds(day):
    return int(datetime(day.year, day.month, day.day,
                        tzinfo=timezone.utc).timestamp())


# в будни объём больше, чем в выходные
def fake_volume(day):
    base = 8000 if day.weekday() < 5 else 4000
    return base + (day.toordinal() * 7919) % 1500


def fake_close(day):
    return 20000 + (day.toordinal() * 104729) % 5000


class FakeResponse:
    def __init__(self, data=None, text="", content=b""):
        self.data = data
        self.text = text
        self.content = content

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, last_day=None, broken_source=None,
                 fear_greed_fix=None):
        self.last_day = last_day or yesterday()
        # какой источник недоступен
        self.broken_source = broken_source
        # {дата: исправленное значение индекса}
        self.fear_greed_fix = fear_greed_fix or {}

    def get(self, url, timeout=None, params=None):
        if self.broken_source and self.broken_source in url:
            raise ConnectionError("источник недоступен")
        if "okx" in url:
            return self.okx(params)
        if "cbr" in url:
            return self.cbr(params)
        if "alternative" in url:
            return self.fear_greed()
        return self.fred(params)

    def okx(self, params):
        before = datetime.fromtimestamp(int(params["after"]) / 1000,
                                        timezone.utc).date()
        page = []
        day = min(before - timedelta(days=1), self.last_day)
        while day >= date(2018, 1, 11) and len(page) < int(params["limit"]):
            close = fake_close(day)
            page.append([str(utc_seconds(day) * 1000), str(close),
                         str(close * 1.02), str(close * 0.98), str(close),
                         str(fake_volume(day)), "0", "0", "1"])
            day = day - timedelta(days=1)
        return FakeResponse({"code": "0", "data": page})

    def cbr(self, params):
        start = datetime.strptime(params["date_req1"], "%d/%m/%Y").date()
        end = datetime.strptime(params["date_req2"], "%d/%m/%Y").date()
        end = min(end, self.last_day)
        records = ""
        day = start
        while day <= end:
            if day.weekday() < 5:
                records += (f'<Record Date="{day:%d.%m.%Y}" Id="R01235">'
                            '<Nominal>1</Nominal><Value>90,5000</Value>'
                            '</Record>')
            day = day + timedelta(days=1)
        xml = f'<?xml version="1.0"?><ValCurs ID="R01235">{records}</ValCurs>'
        return FakeResponse(content=xml.encode())

    def fear_greed(self):
        data = []
        day = self.last_day
        while day >= date(2018, 2, 1):
            value = self.fear_greed_fix.get(day, 50)
            data.append({"value": str(value),
                         "value_classification": "Neutral",
                         "timestamp": str(utc_seconds(day))})
            day = day - timedelta(days=1)
        return FakeResponse({"data": data})

    def fred(self, params):
        start = date.fromisoformat(params["cosd"])
        end = min(date.fromisoformat(params["coed"]), self.last_day)
        lines = ["observation_date,DFF"]
        day = start
        while day <= end:
            lines.append(f"{day.isoformat()},4.33")
            day = day + timedelta(days=1)
        return FakeResponse(text="\n".join(lines))


@pytest.fixture
def session():
    return FakeSession()
