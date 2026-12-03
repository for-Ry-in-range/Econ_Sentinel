import json
from unittest.mock import MagicMock, patch

import pytest

from lambdas.api import handler


@pytest.fixture
def db():
    fake = MagicMock()
    # "replace the dynamodb_client variable in handler.py with fake (no code) and records uses of dynamodb_client"
    with patch.object(handler, 'dynamodb_client', fake):
        yield fake


def put_alert(body):
    event = {
        'httpMethod': 'PUT',
        'path': '/alerts',
        'body': json.dumps(body),
        'requestContext': {'authorizer': {'claims': {'sub': 'user-1'}}},
    }
    return handler.lambda_handler(event, None)


@pytest.mark.parametrize(
    'threshold', 
    [
        0,
        31,
        100
    ]
)
def test_composite_alert_threshold_is_a_score_from_0_to_100(db, threshold):
    response = put_alert({'metric': 'composite_stress_index', 'threshold': threshold, 'email': 'a@b.com'})
    assert response['statusCode'] == 200
    db.save_alert_rule.assert_called_once_with('user-1', 'composite_stress_index', float(threshold), True, 'a@b.com')


@pytest.mark.parametrize(
    'threshold',
    [
        -1,
        100.5, 
        250
    ]
)
def test_composite_alert_threshold_outside_0_to_100_is_rejected(db, threshold):
    response = put_alert({'metric': 'composite_stress_index', 'threshold': threshold})
    assert response['statusCode'] == 400
    db.save_alert_rule.assert_not_called()


def test_percent_thresholds_for_other_metrics_can_go_over_100(db):
    response = put_alert({'metric': 'initial_jobless_claims', 'threshold': 150})
    assert response['statusCode'] == 200


@pytest.mark.parametrize(
    'event_extras',
    [
        {'headers': {'x-user-id': 'someone-else'}},
        {'queryStringParameters': {'user_id': 'someone-else'}},
    ]
)
def test_user_id_is_never_taken_from_headers_or_query_params(db, event_extras):
    event = {'httpMethod': 'GET', 'path': '/alerts', **event_extras} # ** removes the outermost dict braces
    response = handler.lambda_handler(event, None)
    assert response['statusCode'] == 401
    db.get_user_alert_rules.assert_not_called()
