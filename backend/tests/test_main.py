import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.main import GenerateMusicRequest, generate_music


class GenerateMusicTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_music_returns_contract(self):
        result = await generate_music(GenerateMusicRequest(style=" cinematic hip hop "))
        data = result.model_dump()

        self.assertEqual(
            set(data.keys()),
            {"track_id", "status", "style", "audio_url", "cost", "monetized"},
        )
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["style"], "cinematic hip hop")
        self.assertIsInstance(data["cost"], float)
        self.assertIsInstance(data["monetized"], bool)

    async def test_generate_music_rejects_blank_style(self):
        with self.assertRaises(HTTPException) as context:
            await generate_music(GenerateMusicRequest(style="   "))

        self.assertEqual(context.exception.status_code, 422)
        self.assertEqual(context.exception.detail, "Style is required")

    def test_request_model_requires_style(self):
        with self.assertRaises(ValidationError):
            GenerateMusicRequest()
