"""An offline smoke test for the included OpenAPI document."""
from pathlib import Path

import pytest
import yaml

SPEC = yaml.safe_load((Path(__file__).resolve().parents[1] / 'library.yaml').read_text(encoding='utf-8'))

@pytest.mark.parametrize('path', ['/books', '/shelves', '/reviews', '/authors'])
def test_library_operations(path):
    operations = SPEC['paths'][path]
    assert set(operations) == {'get', 'post'}
    assert all('200' in op['responses'] for op in operations.values())

def test_example_server_is_local():
    assert SPEC['servers'] == [{'url': 'http://127.0.0.1:8080'}]
