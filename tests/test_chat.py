import asyncio
import importlib
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import HTTPException


class ChatFailureTests(unittest.TestCase):
    def test_rate_limit_is_not_cached_or_saved(self):
        crud = Mock()
        crud.get_cached_response.return_value = None
        req = httpx.Request("POST", "https://model.invalid")
        response = httpx.Response(429, request=req)
        agent = Mock()
        agent.ask_agent = AsyncMock(side_effect=httpx.HTTPStatusError("busy", request=req, response=response))
        modules = {"app.db.crud": crud, "app.db.models": Mock(), "app.services.agent": agent}
        with patch.dict(sys.modules, modules):
            main = importlib.import_module("app.api.main")
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(main.chat(main.ChatRequest(message="test")))
        self.assertEqual(raised.exception.status_code, 429)
        crud.set_cached_response.assert_not_called()
        crud.save_chat.assert_not_called()