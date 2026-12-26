import {callable} from "@decky/api";
import {findSP} from "@decky/ui";
import {scanArtwork,Candidate} from "./scanner";
import {chooseArtwork} from "./hotkey";
import {MediaScope} from "./context";

const scanWeb=callable<[expectedPage?:string|null,externalFallback?:boolean],{items:Candidate[];error?:string;diagnostic?:string}>("scan_community");
type Selection={selected:Candidate|null; detail:string};

export async function findArtwork(scope?:MediaScope):Promise<Selection>{
  if(scope?.direct){
    try{
      const path=(raw:string)=>new URL(raw).pathname.replace(/\/+$/,"").toLowerCase();
      const imagePath=path(scope.page);
      // A direct Steam image can be downloaded even when CEF does not expose
      // its standalone image document as a debuggable tab.
      const direct:Candidate={url:scope.page,preview:scope.page,width:0,height:0,score:1,fraction:1};
      const web=await scanWeb().catch(()=>({items:[]} as {items:Candidate[]}));
      const same=(web.items||[]).find(x=>{try{return path(x.url)===imagePath;}catch{return false;}});
      return {selected:same?{...direct,title:same.title,width:same.width,height:same.height}:direct,detail:"прямая ссылка Steam"+(same?.title?" · название найдено":"")};
    }catch{return {selected:null,detail:"не удалось проверить прямую ссылку Steam"};}
  }
  const windows:{label:string,view:Window}[]=[];
  const add=(label:string,view:Window|undefined|null)=>{
    if(view&&!windows.some(x=>x.view===view))windows.push({label,view});
  };
  // Both the button and HID shortcut use this identical lookup.
  try {add("SP",findSP());} catch {}
  try {add("фокус",window.SteamUIStore?.GetFocusedWindowInstance()?.BrowserWindow);}catch{}
  add("UI",window);
  try{
    for(const instance of window.SteamUIStore?.WindowStore?.SteamUIWindows||[]){
      const view=instance.BrowserWindow;
      if(view?.document.visibilityState!=="hidden"&&view?.document.hasFocus())add("окно Steam",view);
    }
  }catch{}
  const details:string[]=[];
  for(const entry of scope?[]:windows){
    try{
      if(entry.view.document.visibilityState==="hidden")continue;
      // Use the same non-strict DOM scan as the working manual mode.
      const raw=scanArtwork(false,false,entry.view).items;
      let selected=chooseArtwork(raw);
      details.push(entry.label+": "+raw.length);
      if(selected)return {selected,detail:details.join(" · ")};
      // Importantly: try another method when the selection is ambiguous,
      // not merely when zero URLs were found.
      if(raw.length){
        const strict=scanArtwork(false,true,entry.view).items;
        selected=chooseArtwork(strict);
        details.push("передний план: "+strict.length);
        if(selected)return {selected,detail:details.join(" · ")};
      }
    }catch{details.push(entry.label+": недоступно");}
  }
  try{
    // Steam Community webviews can report document.hasFocus() === false
    // even while their artwork is displayed. The manual path works on Deck.
    const web=scope?.external&&!scope.page?await scanWeb(null,true):scope?await scanWeb(scope.page):await scanWeb();
    const items=web.items||[];
    details.push("браузер: "+items.length);
    if(web.diagnostic)details.push(web.diagnostic);
    const selected=chooseArtwork(items);
    if(selected)return {selected,detail:details.join(" · ")};
    if(web.error)details.push(web.error);
    // The full-size viewer can navigate independently from the initial URL.
    // Retry a uniquely visible media target only on ExternalWeb.
    if(scope?.external&&scope.page&&!items.length){
      const fallback=await scanWeb(null,true);
      const alternate=chooseArtwork(fallback.items||[]);
      details.push("внешняя вкладка: "+(fallback.items||[]).length);
      if(fallback.diagnostic)details.push(fallback.diagnostic);
      if(alternate)return {selected:alternate,detail:details.join(" · ")};
      if(fallback.error)details.push(fallback.error);
    }
  }catch{details.push("браузер: недоступен");}
  return {selected:null,detail:details.join(" · ")};
}
