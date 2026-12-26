const assert=require("node:assert/strict");
const ts=require("typescript"),fs=require("fs"),vm=require("vm");
const compile=path=>ts.transpileModule(fs.readFileSync(path,"utf8"),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
const hotkey={};vm.runInNewContext(compile("src/hotkey.ts"),{exports:hotkey});
const view=()=>({document:{visibilityState:"visible",hasFocus:()=>true}});
const sp=view(),focused=view(),ui=view();
ui.SteamUIStore={GetFocusedWindowInstance:()=>({BrowserWindow:focused})};
let calls=[],webCalls=[],webArgs=[],scans=new Map(),webItems=[];
const big={url:"large",fraction:.4},other={url:"other",fraction:.35};
const api={callable:name=>async(...args)=>{webCalls.push(name);webArgs.push(args);return {items:webItems};}};
const finder={};
vm.runInNewContext(compile("src/finder.ts"),{exports:finder,window:ui,URL,require:name=>{
 if(name==="@decky/api")return api;
 if(name==="@decky/ui")return {findSP:()=>sp};
 if(name==="./hotkey")return hotkey;
 if(name==="./scanner")return {scanArtwork:(_recent,strict,v)=>{calls.push([v,strict]);return {items:scans.get(v)?.[strict?1:0]||[]};}};
 throw new Error(name);
}});
(async()=>{
 scans.set(sp,[[big],[]]);
 for(const entrypoint of ["manual","shortcut"]){
  calls=[];const result=await finder.findArtwork();
  assert.equal(result.selected,big);assert.equal(calls.length,1);assert.equal(calls[0][0],sp);assert.equal(calls[0][1],false);
 }
 scans.set(sp,[[big,other],[big]]);
 assert.equal((await finder.findArtwork()).selected,big);
 scans.set(sp,[[big,other],[big,other]]);scans.set(focused,[[other],[]]);
 assert.equal((await finder.findArtwork()).selected,other);
 assert.equal((await finder.findArtwork()).selected,other);
 scans.clear();assert.equal((await finder.findArtwork()).selected,null);
 assert.equal(webCalls.at(-1),"scan_community");
 webItems=[big];
 for(const source of ["manual","shortcut"]){
   const result=await finder.findArtwork();
   assert.equal(result.selected,big);
   assert.ok(result.detail.includes("браузер: 1"));
   assert.equal(webCalls.at(-1),"scan_community");
 }
 scans.set(sp,[[other],[]]); calls=[];
 const mediaPage="https://steamcommunity.com/app/2050650/images/";
 assert.equal((await finder.findArtwork({page:mediaPage,route:"/steamweb",key:"test"})).selected,big);
 assert.equal(calls.length,0); assert.deepEqual(webArgs.at(-1),[mediaPage]);
 assert.equal((await finder.findArtwork({page:"",external:true,route:"/externalweb",key:"external"})).selected,big);
 assert.deepEqual(webArgs.at(-1),[null,true]);
 const direct="https://images.steamusercontent.com/ugc/123/"+("a".repeat(40))+"/?imw=512";
 webItems=[{...big,url:direct.split("?")[0],title:"Artwork name"},{...other,title:"Wrong"}];
 const directResult=await finder.findArtwork({page:direct,external:true,direct:true,route:"/externalweb",key:"direct"});
 assert.equal(directResult.selected.url,direct);
 assert.equal(directResult.selected.title,"Artwork name");
 webItems=[other];
 const noTab=await finder.findArtwork({page:direct,external:true,direct:true,route:"/externalweb",key:"direct"});
 assert.equal(noTab.selected.url,direct);
 assert.equal(noTab.selected.title,undefined);
 assert.ok(webCalls.every(name=>name==="scan_community"),"both entrypoints must use the exact same backend RPC");
 console.log("Shared finder tests passed: manual-path priority, ambiguous-candidate retry, other windows, identical browser fallback.");
})().catch(err=>{console.error(err);process.exit(1)});
