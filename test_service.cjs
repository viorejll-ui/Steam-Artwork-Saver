const assert=require("node:assert/strict"),ts=require("typescript"),fs=require("fs"),vm=require("vm");
const compile=path=>ts.transpileModule(fs.readFileSync(path,"utf8"),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
const hotkey={};vm.runInNewContext(compile("src/hotkey.ts"),{exports:hotkey,Date,setTimeout,clearTimeout,Map,Number});
let toasts=[],calls=[],finds=[],pending,screenPending,savePending,selected={url:"image",preview:"image",fraction:.4};
const allowed={scope:{page:"https://steamcommunity.com/app/2050650/images/",route:"/steamweb",key:"test"},detail:"галерея"};
let scope={scope:null,detail:"библиотека"};
const events={};
const screenResult={ok:true,seq:1,path:"/tmp/Screenshot.png",size:500,width:1280,height:800,method:"gamescopectl"};
const api={
 callable:name=>async(...args)=>{calls.push([name,...args]);if(name==="capture_screen"){if(screenPending)await screenPending;return screenResult;}if(name==="save_image"){if(savePending)await savePending;return {ok:true,path:"/tmp/name.jpg",size:500};}if(name==="check_folder")return {ok:true,artwork:{ok:true,count:1,path:"/home/deck/Pictures/Steam Artwork"},screenshots:{ok:true,count:0,path:"/home/deck/Pictures/Steam Screenshots"}};if(name==="configure_hotkey")return {active:true,choice:args[0],screen_choice:args[1],seq:0};return {active:true,choice:"triple_l5",screen_choice:"triple_r5",seq:0};},
 toaster:{toast:v=>toasts.push(v)},addEventListener:(name,fn)=>(events[name]=fn),removeEventListener:()=>undefined
};
const window={localStorage:{getItem:key=>key.endsWith("hotkey.v3")?"steam_r4":key.endsWith("screenChoice.v2")?"steam_l4":null},SteamClient:{Input:{RegisterForControllerInputMessages:()=>({unregister(){}})}},addEventListener(){},removeEventListener(){}};
const ex={};
vm.runInNewContext(compile("src/service.ts"),{exports:ex,window,Date,Map,Set,Number,Boolean,setTimeout,clearTimeout,setInterval:()=>1,clearInterval:()=>{},require:name=>{
 if(name==="@decky/api")return api;
 if(name==="./hotkey")return hotkey;
 if(name==="./context")return {getMediaContext:()=>scope};
 if(name==="./finder")return {findArtwork:async s=>{finds.push(s);if(pending)await pending;return {selected,detail:"browser: 1"};}};
 throw new Error(name);
}});
(async()=>{
 const service=new ex.HotkeyService();
 await new Promise(r=>setTimeout(r,5));
 assert.equal(service.choice,"triple_l5");
 assert.ok(service.folderStatus.includes("Steam Artwork"));
 assert.ok(service.folderStatus.includes("Steam Screenshots"));
 assert.equal(service.screenChoice,"triple_r5");
 assert.equal(calls.find(c=>c[0]==="configure_hotkey")[1],"triple_l5");
 assert.equal(calls.find(c=>c[0]==="configure_hotkey")[2],"triple_r5");
 // Switch to the old combinations independently, then return to the new defaults.
 service.select("rear");service.selectScreen("screen");
 await new Promise(r=>setTimeout(r,5));
 assert.equal(calls.filter(c=>c[0]==="configure_hotkey").at(-1)[1],"rear");
 assert.equal(calls.filter(c=>c[0]==="configure_hotkey").at(-1)[2],"screen");
 service.select("double_l5");service.selectScreen("double_r5");
 await new Promise(r=>setTimeout(r,5));
 assert.equal(calls.filter(c=>c[0]==="configure_hotkey").at(-1)[1],"double_l5");
 assert.equal(calls.filter(c=>c[0]==="configure_hotkey").at(-1)[2],"double_r5");
 service.select("triple_l5");service.selectScreen("triple_r5");
 await new Promise(r=>setTimeout(r,5));
 toasts=[];calls=[];
 // Any press outside the media section must be a complete no-op.
 await service.saveOpened();
 assert.equal(finds.length,0);assert.equal(calls.length,0);assert.equal(toasts.length,0);
 scope=allowed;await service.saveOpened();
 assert.equal(finds.length,1);assert.equal(calls.filter(c=>c[0]==="save_image").length,1);assert.equal(toasts.length,1);assert.equal(toasts[0].title,"Изображение сохранено");assert.equal(toasts[0].showToast,true);
 // Navigation away while the scanner runs: discard the stale result.
 toasts=[];calls=[];let release;
 pending=new Promise(r=>release=r);
 const wait=service.saveOpened();scope={scope:null,detail:"библиотека"};release();await wait;
 assert.equal(calls.length,0);assert.equal(toasts.length,0);
 // A media grid without a big photo is silent.
 pending=undefined;scope=allowed;selected=null;await service.saveOpened();
 assert.equal(calls.length,0);assert.equal(toasts.length,0);
 // Screen capture is independent of the media viewer; duplicate events are silent.
 scope={scope:null,detail:"библиотека"};toasts=[];calls=[];
 let completeScreenshot;
 screenPending=new Promise(r=>completeScreenshot=r);
 const pendingScreenshot=service.manualScreen();
 await new Promise(r=>setTimeout(r,5));
 assert.equal(toasts.length,0,"no toast while screenshot is still being written");
 completeScreenshot();await pendingScreenshot;screenPending=undefined;
 assert.equal(calls.filter(c=>c[0]==="capture_screen").length,1);
 assert.equal(toasts.length,1);
 assert.ok(service.screenStatus.includes("1280"));assert.equal(toasts[0].title,"Скриншот сделан");assert.equal(toasts[0].showToast,true);
 events.artwork_screen_result(screenResult);
 assert.equal(toasts.length,1);
 events.artwork_screen_result({ok:false,seq:2,error:"no PNG"});
 assert.equal(toasts.length,1);
 assert.ok(service.screenStatus.includes("no PNG"));
 // HID event for the new artwork combination cannot download outside media.
 calls=[];toasts=[];scope={scope:null,detail:"библиотека"};
 events.artwork_hotkey(1,"triple_l5");
 await new Promise(r=>setTimeout(r,5));
 assert.equal(calls.length,0);
 assert.equal(toasts.length,0);
 // A correctly scoped new chord downloads exactly once.
 service.lastTrigger=0;
 scope=allowed;selected={url:"image",preview:"image",fraction:.4};
 let completeSave;
 savePending=new Promise(r=>completeSave=r);
 events.artwork_hotkey(2,"triple_l5");
 events.artwork_hotkey(2,"triple_l5");
 await new Promise(r=>setTimeout(r,15));
 assert.equal(toasts.length,0,"no toast while image is still being written");
 completeSave();await new Promise(r=>setTimeout(r,15));savePending=undefined;
 assert.equal(calls.filter(c=>c[0]==="save_image").length,1);
 assert.equal(toasts.length,1);
 service.stop();
 console.log("Service regression tests passed: outside media no RPC/no toast, inside media saves, navigation cancels, empty gallery stays silent.");
})().catch(err=>{console.error(err);process.exit(1);});
