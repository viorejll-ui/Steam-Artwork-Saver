const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const base = "https://images.steamusercontent.com/ugc/123/" + 'a'.repeat(40) + "/";
class Img {
  constructor(url,w,h){this.tagName="IMG";this.src=this.currentSrc=url;this.naturalWidth=w*2;this.naturalHeight=h*2;this.w=w;this.h=h;}
  getAttribute(name){return name==="alt"?this.title||"":null}
  closest(){return null}
  contains(el){return el===this}
  getBoundingClientRect(){return {width:this.w,height:this.h,left:0,top:0,right:this.w,bottom:this.h}}
}
const large = new Img(base+'?imw=500',400,300); large.title="Ada x Grace";
const small = new Img(base+'?imw=100',100,100);
const wrong = new Img('https://example.com/ugc/123/'+'a'.repeat(40)+'/',800,600);
const context = {URL,location:{href:'https://steamcommunity.com/'},document:{querySelectorAll:()=>[small,wrong,large],hasFocus:()=>true,visibilityState:"visible",elementFromPoint:()=>large},HTMLImageElement:Img,HTMLAnchorElement:class{},getComputedStyle:()=>({display:'block',visibility:'visible',opacity:1}),innerWidth:1000,innerHeight:800,performance:{getEntriesByType:()=>[]}};
context.window=context;
const result=vm.runInNewContext(fs.readFileSync('scanner.js','utf8'),context);
assert.equal(result.items.length,1); assert.equal(result.items[0].url,base); assert.equal(result.items[0].preview,large.src); assert.equal(result.items[0].width,800);assert.equal(result.items[0].title,"Ada x Grace");
console.log("Scanner test passed: visible image selection, deduplication, resize removal and rejecting non-Steam hosts.");

const strict=vm.runInNewContext(fs.readFileSync("scanner_hotkey.js","utf8"),context);
assert.equal(strict.items.length,1);assert.equal(strict.items[0].url,base);assert.ok(strict.items[0].fraction>=.1);
console.log("Foreground selection test passed.");

// A responsive image must not be counted twice, even if its src is stale.
const alternate = base.replace('a'.repeat(40),'b'.repeat(40));
large.src=alternate;
context.document.querySelectorAll=()=>[large];
const responsive=vm.runInNewContext(fs.readFileSync('scanner.js','utf8'),context);
assert.equal(responsive.items.length,1);assert.equal(responsive.items[0].url,base);
large.currentSrc='https://example.com/image.jpg';
const unrelated=vm.runInNewContext(fs.readFileSync('scanner.js','utf8'),context);
assert.equal(unrelated.items.length,0);
console.log("Responsive image test passed.");
