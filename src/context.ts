import {findSP,Router} from "@decky/ui";

export type MediaScope={page:string;route:string;key:string;external?:boolean;direct?:boolean};
export type ContextResult={scope:MediaScope|null;detail:string};

// ExternalWeb frequently opens the image itself on Steam's UGC CDN, not
// a community HTML page. Match exactly the same host/path allowlist as Python.
export function isSteamImage(raw:unknown):raw is string {
  if(typeof raw!=="string")return false;
  try {
    const u=new URL(raw);
    return /^(https?:)$/.test(u.protocol)&&!u.username&&!u.password&&!u.port&&
      (/^(?:[a-z0-9-]+\.)*steamusercontent\.com$/i.test(u.hostname)||/^steamuserimages-[a-z0-9-]+\.akamaihd\.net$/i.test(u.hostname))&&
      /^\/ugc\/\d+\/[a-f0-9]{20,128}\/?$/i.test(u.pathname);
  }catch{return false;}
}
function addressLabel(raw:unknown):string {
  try {
    if(typeof raw!=="string"||!raw)return "адрес неизвестен";
    if(isSteamImage(raw))return "Steam CDN /ugc";
    const u=new URL(raw);
    return (u.hostname+u.pathname.replace(/\/(id|profiles)\/[^/]+/,"/$1/…")).slice(0,100);
  }catch{return "адрес неизвестен";}
}
// Accept only the Steam Community sections that contain user artwork/screenshots.
// A shared file's actual category is checked in the browser scanner.
export function mediaPage(raw:string):string|null {
  if(isSteamImage(raw))return "direct";
  try {
    const u=new URL(raw);
    if(u.protocol!=="https:"&&u.protocol!=="http:")return null;
    if(!["steamcommunity.com","www.steamcommunity.com"].includes(u.hostname.toLowerCase())||u.username||u.password||u.port)return null;
    const path=u.pathname.toLowerCase().replace(/\/+$/,"");
    if(path==="/sharedfiles/filedetails"&&/^\d+$/.test(u.searchParams.get("id")||""))return "details";
    if(/^\/(?:app\/\d+|id\/[^/]+|profiles\/\d+)\/(?:images|artwork|screenshots)$/.test(path))return "gallery";
    if(/^\/(?:app\/\d+|id\/[^/]+|profiles\/\d+)$/.test(path)&&/^(images|artwork|screenshots)$/.test(u.searchParams.get("section")||""))return "gallery";
  }catch{}
  return null;
}
export function pageKey(raw:string):string {
  try {
    const u=new URL(raw);
    return u.hostname.replace(/^www\./,"").toLowerCase()+u.pathname.toLowerCase().replace(/\/+$/,"")+
      "|"+(u.searchParams.get("id")||"")+"|"+(u.searchParams.get("appid")||"")+"|"+(u.searchParams.get("section")||"");
  }catch{return "";}
}
function routePath(raw:unknown):string {
  if(typeof raw!=="string"||!raw)return "";
  try{return new URL(raw,"https://steamloopback.host").pathname.replace(/^\/routes(?=\/)/,"").replace(/\/+$/,"")||"/";}catch{return "";}
}
function browserRoute(route:string) {
  return /^\/(?:steamweb|steamwebtab|externalweb|community|browser)(?:\/|$)/i.test(route);
}

// Steam's navigation state is independent of document.hasFocus() in its
// separate webview. Never reintroduce the old focus rejection.
export function getMediaContext(allowMenu=false):ContextResult {
  try {
    const sp=(()=>{try{return findSP();}catch{return undefined;}})();
    const store=window.SteamUIStore || sp?.SteamUIStore || Router;
    if(!store)return {scope:null,detail:"контекст Steam недоступен"};
    let main=store.WindowStore?.GamepadUIMainWindowInstance;
    if(!main){try{main=store.GetFocusedWindowInstance?.();}catch{}}
    const root=main?.BrowserWindow||sp||window;
    const history=(main as unknown as {m_history?:{location?:{pathname?:string;key?:string;state?:{strURL?:string;url?:string}}}})?.m_history;
    const route=routePath(history?.location?.pathname||main?.m_locationPathname||root.location?.pathname);
    if(store.IsAnyAppRunning?.()===true||Boolean(store.MainRunningAppID)||
      (Array.isArray(store.RunningApps)&&store.RunningApps.length>0))return {scope:null,detail:"игра запущена"};
    if(store.GetShowingLockScreen?.()===true)return {scope:null,detail:"экран заблокирован"};
    if(!allowMenu&&main?.MenuStore?.IsAnySideMenuVisible?.()===true)return {scope:null,detail:"меню Steam открыто"};
    // Main route must be web/community, not the library, settings or preferences.
    const context=store.NavigationManager?.m_ActiveContext || root.FocusNavController?.m_ActiveContext;
    const view=context?.m_activeBrowserView;
    const activeURL=(view?.URL||view?.m_URL||"");
    const manager=root.MainWindowBrowserManager || sp?.MainWindowBrowserManager || window.MainWindowBrowserManager;
    // Some releases show community pages in a browser attached to app details;
    // only allow this if Steam explicitly has an active browser for the media.
    const attached=/^\/library\/app\/\d+(?:\/|$)/.test(route)&&Boolean(mediaPage(activeURL))&&context?.BIsActive?.()===true;
    if(!browserRoute(route)&&!attached)return {scope:null,detail:"раздел "+(route||"неизвестен")};
    // ExternalWeb has a separate browser from the normal Steam store manager.
    // On Deck, its route is /externalweb and the normal manager URL may be
    // stale (confirmed by the 0.7.0 device diagnostics).
    if(/^\/externalweb(?:\/|$)/i.test(route)){
      const locationState=history?.location?.state;
      const nativeState=root.history?.state?.state||root.history?.state;
      const stateURL=locationState?.strURL||locationState?.url||nativeState?.strURL||nativeState?.url||"";
      // If the route explicitly identifies a non-Steam webpage, never scan
      // other browser tabs. A Steam shell or stale manager is not evidence
      // that the dedicated ExternalWeb view is outside a media gallery.
      if(typeof stateURL==="string"&&/^https?:/i.test(stateURL)&&!isSteamImage(stateURL)){
        try {
          const u=new URL(stateURL);
          if(!["steamcommunity.com","www.steamcommunity.com","steamloopback.host"].includes(u.hostname))
            return {scope:null,detail:route+" · внешний сайт: "+addressLabel(stateURL)};
        }catch{}
      }
      const direct=[activeURL,stateURL].find(v=>isSteamImage(v));
      if(direct)return {scope:{page:direct,external:true,direct:true,route,key:route+"|"+pageKey(direct)},detail:route+" · прямое изображение Steam"};
      const exact=[activeURL,stateURL].find(v=>typeof v==="string"&&mediaPage(v));
      if(exact)return {scope:{page:exact,external:true,route,key:route+"|"+pageKey(exact)},detail:route+" · галерея Steam"};
      // Only for the confirmed ExternalWeb route: ask CDP for a single
      // visible Steam media page instead of trusting unrelated store state.
      return {scope:{page:"",external:true,route,key:route+"|external|"+(history?.location?.key||"")+"|"+pageKey(stateURL||activeURL)},detail:route+" · поиск вкладки изображений · "+addressLabel(stateURL||activeURL)};
    }
    const currentURL=activeURL||manager?.m_URL||"";
    const category=mediaPage(currentURL);
    if(!category)return {scope:null,detail:route+" · "+(currentURL?"не раздел изображений: "+addressLabel(currentURL):"адрес вкладки неизвестен")};
    return {scope:{page:currentURL,direct:category==="direct",route,key:route+"|"+pageKey(currentURL)},detail:route+" · "+(category==="gallery"?"галерея":"страница изображения")};
  }catch{
    return {scope:null,detail:"не удалось проверить текущий раздел Steam"};
  }
}
