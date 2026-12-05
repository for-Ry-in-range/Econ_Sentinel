"""
Run from the repo root:  python -m pytest ingestion/tests
"""

from datetime import date, timedelta
from unittest.mock import MagicMock

import requests

from ingestion import fred_client
from ingestion.fred_client import FRED_BASE_URL, FREDClient


# Fake FRED response
def fred_response(observations):
    response = MagicMock()
    response.json.return_value = {'observations': observations}
    return response


# Create a FRED Client to use, but patch client.session calls
def make_client(response=None, error=None):
    client = FREDClient(api_key='key')
    client.session = MagicMock()
    if error is not None:
        client.session.get.side_effect = error
    else:
        client.session.get.return_value = response
    return client


# fetch_series

def test_fetch_series_requests_latest_observation_in_last_90_days():
    client = make_client(fred_response([{'date': '2025-09-06', 'value': '231000'}]))

    result = client.fetch_series('ICSA')

    url = client.session.get.call_args.args[0]
    params = client.session.get.call_args.kwargs['params']
    assert url == FRED_BASE_URL
    assert params['series_id'] == 'ICSA'
    assert params['api_key'] == 'key'
    assert params['file_type'] == 'json'
    assert params['sort_order'] == 'desc'
    assert params['limit'] == 1
    assert params['observation_start'] == (date.today() - timedelta(days=90)).isoformat()
    assert result == {'series_id': 'ICSA', 'data': [{'date': '2025-09-06', 'value': '231000'}]}


def test_fetch_series_returns_none_when_no_observations():
    client = make_client(fred_response([]))
    assert client.fetch_series('ICSA') is None


def test_fetch_series_returns_none_when_latest_value_is_missing():
    client = make_client(fred_response([{'date': '2025-09-06', 'value': '.'}]))
    assert client.fetch_series('ICSA') is None


def test_fetch_series_returns_none_on_http_error():
    response = fred_response([])
    response.raise_for_status.side_effect = requests.HTTPError('500')
    client = make_client(response)
    assert client.fetch_series('ICSA') is None


def test_fetch_series_returns_none_on_connection_error():
    client = make_client(error=requests.ConnectionError('down'))
    assert client.fetch_series('ICSA') is None


# fetch_series_range (the happy path and all-missing case are in test_backfill.py)

def test_fetch_series_range_returns_none_on_request_error():
    client = make_client(error=requests.Timeout('slow'))
    assert client.fetch_series_range('T10Y2Y', date(2025, 9, 1), date(2025, 9, 30)) is None


# fetch_all / fetch_all_range

SERIES = {'initial_jobless_claims': 'ICSA', 'yield_curve_10y2y': 'T10Y2Y'}


def test_fetch_all_tags_each_result_with_its_metric_name(monkeypatch):
    monkeypatch.setattr(fred_client, 'FRED_SERIES', SERIES)  # monkeypatch modifies FRED_SERIES just for this func
    client = FREDClient(api_key='key')
    client.fetch_series = MagicMock(side_effect=lambda sid: {'series_id': sid, 'data': []})

    results = client.fetch_all()

    assert [(r['series_id'], r['metric_name']) for r in results] == [
        ('ICSA', 'initial_jobless_claims'),
        ('T10Y2Y', 'yield_curve_10y2y'),
    ]


def test_fetch_all_skips_series_that_fail(monkeypatch):
    monkeypatch.setattr(fred_client, 'FRED_SERIES', SERIES)
    client = FREDClient(api_key='key')
    client.fetch_series = MagicMock(
        side_effect=lambda sid: None if sid == 'ICSA' else {'series_id': sid, 'data': []}
    )

    results = client.fetch_all()

    assert [r['series_id'] for r in results] == ['T10Y2Y']


def test_fetch_all_range_passes_dates_and_skips_failures(monkeypatch):
    monkeypatch.setattr(fred_client, 'FRED_SERIES', SERIES)
    client = FREDClient(api_key='key')
    client.fetch_series_range = MagicMock(
        side_effect=lambda sid, s, e: None if sid == 'T10Y2Y' else {'series_id': sid, 'data': [{}]}
    )
    start, end = date(2025, 1, 1), date(2025, 2, 1)

    results = client.fetch_all_range(start, end)

    assert client.fetch_series_range.call_args_list[0].args == ('ICSA', start, end)
    assert results == [{'series_id': 'ICSA', 'data': [{}], 'metric_name': 'initial_jobless_claims'}]
