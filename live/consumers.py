import asyncio

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from . import notify
from .notify import group


class LiveConsumer(AsyncJsonWebsocketConsumer):
    """One per open page. It only delivers news; everything a student does still goes through normal requests."""

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated or (user.banned == "all" and not user.is_staff):
            return await self.close()
        notify.LOOP = asyncio.get_running_loop()
        self.group = group(user.pk)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        for n in await self.waiting(user):  # nudges that came while they were away
            await self.send_json(n)

    @database_sync_to_async
    def waiting(self, user):
        return [nudge_news(n) for n in user.nudges_in.filter(seen=False).select_related("sender").order_by("pk")[:3]]

    async def disconnect(self, code):
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        pass

    async def news(self, event):
        await self.send_json(event["news"])


def nudge_news(n):
    return {"t": "note", "title": f"{n.sender.first} nudged you", "body": n.text, "url": f"/people/{n.sender_id}/", "nudge": n.pk}
