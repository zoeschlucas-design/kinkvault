import assert from "node:assert/strict";
import {screenResponse} from "../cloudflare/iphone.mjs";
const id="a".repeat(24), other="b".repeat(24);
const page={items:[{id,media_type:"video",url:"unsafe",thumb_url:"poster",assets:[{media_type:"image",url:"raw"}]},
  {id:other,media_type:"video",url:"unsafe",assets:[{url:"raw"}]}],
  user:{avatar_url:"/api/files/kv/avatars/"+id+"/image.jpg",cover_url:"https://external.invalid/"}};
await screenResponse(page, async ids => {
  assert.deepEqual(ids,[id,other]);
  return {[id]:"approved",[other]:"restricted"};
});
assert.equal(page.items[0].assets[0].url,"/api/mobile/visual/"+id+"?index=0");
assert.equal(page.items[0].thumb_url,"/api/mobile/visual/"+id+"?index=-1&slot=thumb");
assert.equal(page.items[1].url,"/iphone-rope.svg");
assert.equal(page.items[1].assets.length,0);
assert.equal(page.user.avatar_url,"/api/mobile/visual/"+id+"?slot=avatar");
assert.equal(page.user.cover_url,null);
await screenResponse(page.items, async()=>{throw new Error("offline")});
assert.equal(page.items[0].url,"/iphone-pending.svg");
console.log("PASS native response screening and offline fallback");
