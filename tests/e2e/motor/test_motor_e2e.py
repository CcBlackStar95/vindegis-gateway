"""Motor end-to-end test through client -> gateway -> tunnel -> mongod.

The compose stack in this directory must be running. Run it through
``tests/e2e/motor/run.sh`` (Linux/CI) or ``tests/e2e/motor/run.ps1`` (Windows).
"""

import asyncio
import json
import os
import unittest
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

MOTOR_URI = os.environ.get(
    "MOTOR_URI", "mongodb://127.0.0.1:27018/?directConnection=true"
)
MOTOR_GATEWAY_URL = os.environ.get(
    "MOTOR_GATEWAY_URL", "ws://127.0.0.1:18080/tunnel/mongo"
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOKENS = json.loads(
    (ROOT / "tests" / "fixtures" / "tokens.json").read_text(encoding="utf-8")
)

DB_NAME = "motor_e2e"
COLLECTION = "widgets"
TUNNEL_MAX_AGE_SECONDS = 3


class MotorEndToEndTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncIOMotorClient(
            MOTOR_URI,
            serverSelectionTimeoutMS=30000,
            retryWrites=True,
        )
        self.collection = self.client[DB_NAME][COLLECTION]

    async def asyncTearDown(self):
        self.client.close()

    async def test_01_insert_find_and_aggregate(self):
        """The driver reaches a real mongod through the full chain."""
        await self.collection.drop()
        await self.collection.insert_many(
            [
                {"name": "alpha", "kind": "fruit", "qty": 2},
                {"name": "beta", "kind": "fruit", "qty": 3},
                {"name": "gamma", "kind": "vegetable", "qty": 5},
            ]
        )

        found = (
            await self.collection.find({}, {"_id": 0})
            .sort("name", 1)
            .to_list(length=10)
        )
        self.assertEqual(
            [document["name"] for document in found],
            ["alpha", "beta", "gamma"],
        )

        grouped = (
            await self.collection.aggregate(
                [
                    {"$match": {"kind": "fruit"}},
                    {
                        "$group": {
                            "_id": "$kind",
                            "count": {"$sum": 1},
                            "total": {"$sum": "$qty"},
                        }
                    },
                ]
            ).to_list(length=10)
        )
        self.assertEqual(grouped, [{"_id": "fruit", "count": 2, "total": 5}])

    async def test_02_websocket_without_role_is_forbidden(self):
        """A valid token without db-tunnel is refused at the gateway."""
        try:
            async with connect(
                MOTOR_GATEWAY_URL,
                additional_headers={
                    "Authorization": f"Bearer {TOKENS['no_role']}"
                },
                open_timeout=10,
                ping_interval=None,
            ):
                self.fail(
                    "gateway accepted a token without the db-tunnel role"
                )
        except InvalidStatus as exc:
            self.assertEqual(exc.response.status_code, 403)

    async def test_03_reconnects_after_tunnel_max_age(self):
        """A socket closed at the tunnel max age is replaced transparently."""
        marker = "after-forced-close"
        await self.collection.delete_many({"marker": marker})
        await self.collection.insert_one({"name": "before", "marker": marker})
        self.assertIsNotNone(await self.collection.find_one({"marker": marker}))

        await asyncio.sleep(TUNNEL_MAX_AGE_SECONDS + 2)

        self.assertIsNotNone(await self.collection.find_one({"marker": marker}))
        await self.collection.insert_one({"name": "after", "marker": marker})
        names = {
            document["name"]
            for document in await self.collection.find(
                {"marker": marker}
            ).to_list(length=10)
        }
        self.assertEqual(names, {"before", "after"})
