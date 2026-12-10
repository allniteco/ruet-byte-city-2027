import asyncio, json, sys, uuid, httpx
sys.path.insert(0, '.')
from tests.replay import replay
night = json.load(open('tests/data/night0.json', encoding='utf-8'))
sid = 'EXT-' + uuid.uuid4().hex[:8]
for d in night['deliveries']:
    d['event']['session_id'] = sid
async def main():
    async with httpx.AsyncClient(base_url=sys.argv[1], timeout=10) as c:
        f = await replay(c, night)
        print('external Night 0 failures:', f)
asyncio.run(main())
