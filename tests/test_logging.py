import json
import logging

import pytest

from src import logging_setup


@pytest.fixture(autouse=True)
def fresh_logger():
    def reset():
        logging_setup._DONE = False
        logger = logging.getLogger("equity")
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()

    reset()
    yield
    reset()


def test_stdout_handler_when_env_set(monkeypatch, capsys):
    monkeypatch.setenv("EQUITY_LOG_STDOUT", "1")
    logging_setup.setup_logging()
    logging.getLogger("equity").info("hello")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert json.loads(line)["msg"] == "hello"


def test_no_stdout_by_default(monkeypatch, capsys):
    monkeypatch.delenv("EQUITY_LOG_STDOUT", raising=False)
    logging_setup.setup_logging()
    logging.getLogger("equity").info("hello")
    assert capsys.readouterr().out == ""
