import {callable, toaster, addEventListener, removeEventListener} from "@decky/api";
import {Candidate} from "./scanner";
import {findArtwork} from "./finder";
import {getMediaContext} from "./context";
import {ChordDetector, Shortcut, LABELS, ScreenShortcut, SCREEN_LABELS} from "./hotkey";

type Reply = {ok: boolean; path?: string; original?: boolean; size?: number; error?: string};
type ScreenReply=Reply&{seq:number;width?:number;height?:number;method?:string};
const captureScreen=callable<[],ScreenReply>("capture_screen");
const download = callable<[string,string,string], Reply>("save_image");
type FolderReply={ok:boolean;path?:string;count?:number;latest?:string;error?:string};
const folderCheck=callable<[], FolderReply&{artwork?:FolderReply;screenshots?:FolderReply}>("check_folder");
type RawStatus={choice:Shortcut;active:boolean;nodes:number;reports:number;left?:boolean;right?:boolean;seq:number;age_ms?:number|null;error?:string;screen_enabled?:boolean;screen_choice?:ScreenShortcut;screen_seq?:number;screen_left?:boolean;screen_right?:boolean;screen_busy?:boolean;screen_result?:ScreenReply|null;screen_result_age_ms?:number|null};
const configureRaw=callable<[Shortcut,ScreenShortcut?],RawStatus>("configure_hotkey");
const getRawStatus=callable<[],RawStatus>("hotkey_status");
const KEY = "SteamArtworkSaver.hotkey.v4";
const SCREEN_KEY="SteamArtworkSaver.screenChoice.v3";
async function withTimeout<T>(promise:Promise<T>,ms:number,message:string):Promise<T> {
  let timer:ReturnType<typeof setTimeout>|undefined;
  try {return await Promise.race([promise,new Promise<T>((_,reject)=>{timer=setTimeout(()=>reject(new Error(message)),ms);})]);}
  finally {if(timer!==undefined)clearTimeout(timer);}
}
function initialChoice(): Shortcut {
  try {
    const saved=window.localStorage.getItem(KEY);
    if (saved==="triple_l5" || saved==="double_l5" || saved==="steam_r4" || saved==="rear" || saved==="sticks" || saved==="off") return saved;
  } catch {}
  return "triple_l5";
}

function initialScreen():ScreenShortcut {
  try {
    const saved=window.localStorage.getItem(SCREEN_KEY);
    if(saved==="triple_r5"||saved==="double_r5"||saved==="steam_l4"||saved==="screen"||saved==="off")return saved;
  }catch{}
  return "triple_r5";
}
export class HotkeyService {
  choice: Shortcut = initialChoice();
  screenChoice=initialScreen();
  screenStatus="Скриншоты: ожидание комбинации";
  screenInput="Проверка контроллера…";
  screenBusy=false;
  private screenResultSeq=0;
  private screenEvent?: (result:ScreenReply)=>void;
  available = false;
  status = "Горячая клавиша: ожидание Steam Input…";
  busy = false;
  folderStatus = "Проверка папки…";
  inputStatus = "Проверка физического контроллера…";
  searchDiagnostic = "";
  contextDiagnostic = "Последнее нажатие: ожидаю комбинацию." ;
  private rawActive = false;
  private rawSeq = 0;
  private rawPoll?: ReturnType<typeof setInterval>;
  private rawPolling = false;
  private rawEvent?: (seq:number,choice:Shortcut)=>void;
  private lastTrigger = 0;
  private configGeneration=0;
  private disposed = false;
  private unregister?: () => void;
  private retry?: ReturnType<typeof setTimeout>;
  private attempts=0;
  private listeners=new Set<()=>void>();
  private detector = new ChordDetector(this.choice, () => {if(!this.rawActive)this.trigger("Steam Input");});
  constructor() {
    this.register();
    try {this.rawEvent=addEventListener<[number,Shortcut]>("artwork_hotkey", (seq,choice)=>this.receiveRaw(seq,choice));} catch {}
    try {this.screenEvent=addEventListener<[ScreenReply]>("artwork_screen_result",result=>this.applyScreenResult(result,true));}catch{}
    void this.configureInput();
    this.rawPoll=setInterval(()=>void this.pollRaw(),800);
    void this.checkFolder();
    window.addEventListener("blur", this.reset);
  }
  private reset = () => this.detector.reset();
  subscribe(listener:()=>void) {this.listeners.add(listener);return () => {this.listeners.delete(listener);};}
  private changed() {for(const listener of this.listeners)listener();}
  private update(status:string) {this.status=status;this.changed();}
  select(choice:Shortcut) {
    this.choice=choice;
    this.detector.setChoice(choice);
    try {window.localStorage.setItem(KEY,choice);} catch {}
    void this.configureInput();
    this.changed();
  }
  selectScreen(choice:ScreenShortcut){
    this.screenChoice=choice;
    try{window.localStorage.setItem(SCREEN_KEY,choice);}catch{}
    void this.configureInput();this.changed();
  }
  private applyScreenResult(result:ScreenReply,notify:boolean){
    if(this.disposed||!result||!Number.isInteger(result.seq)||result.seq<=this.screenResultSeq)return;
    this.screenResultSeq=result.seq;
    if(result.ok&&result.path&&result.size){
      this.screenStatus="Скриншот сохранён: "+result.path+
        (result.width&&result.height?"\n"+result.width+" × "+result.height:"")+
        (result.method?" · "+result.method:"");
      if(notify){this.toast(result.path.split("/").pop()||"PNG","Скриншот сделан");void this.checkFolder();}
    }else{
      this.screenStatus="Скриншот: "+(result.error||"файл не записан");
    }
    this.changed();
  }
  async manualScreen(){
    if(this.disposed||this.screenBusy)return;
    this.screenBusy=true;
    this.screenStatus="Захват экрана…";
    this.changed();
    try{
      const result=await withTimeout(captureScreen(),55000,"Backend скриншота не ответил");
      if(!result.seq){this.screenStatus=result.error||"Скриншот не выполнен";this.changed();}
      else this.applyScreenResult(result,true);
    }catch(error){this.screenStatus="Скриншот: "+String(error);this.changed();}
    finally{this.screenBusy=false;this.changed();}
  }
  private trigger(source:string) {
    if(this.disposed||this.choice==="off"||this.busy||Date.now()-this.lastTrigger<1300)return;
    this.lastTrigger=Date.now();
    void this.saveOpened();
  }
  private receiveRaw(seq:number,choice:Shortcut) {
    if(this.disposed||choice!==this.choice||!Number.isInteger(seq)||seq<=this.rawSeq)return;
    this.rawSeq=seq; this.rawActive=true;
    this.trigger("HID");
  }
  private displayRaw(info:RawStatus) {
    const active=info.active;
    this.rawActive=active;
    this.screenBusy=Boolean(info.screen_busy);
    const screenButtons=(this.screenChoice==="triple_r5"||this.screenChoice==="double_r5")?["R5"]:this.screenChoice==="steam_l4"?["STEAM","L4"]:["L4","R4"];
    const artButtons=(this.choice==="triple_l5"||this.choice==="double_l5")?["L5"]:this.choice==="steam_r4"?["STEAM","R4"]:this.choice==="sticks"?["L3","R3"]:["L5","R5"];
    const state=(name:string,held?:boolean)=>name+(held?" нажата":" отпущена");
    const states=(names:string[],a?:boolean,b?:boolean)=>names.map((name,i)=>state(name,i===0?a:b)).join(" · ");
    this.screenInput=this.screenChoice!=="off"
      ? (active?SCREEN_LABELS[this.screenChoice]+": "+states(screenButtons,info.screen_left,info.screen_right)+"\nРаспознано комбинаций: "+(info.screen_seq??0):"HID: "+(info.error||"контроллер не подключён"))
      : "Горячая клавиша скриншотов выключена.";
    const label=LABELS[this.choice];
    const fallback=this.choice==="steam_r4"||(this.choice==="triple_l5"||this.choice==="double_l5")?"Для "+label+" необходим HID.":"Steam Input: "+(this.available?"подключён":"недоступен");
    this.inputStatus=this.choice==="off"?"Комбинация выключена.":
      active? "Контроллер HID: подключён\n"+label+": "+states(artButtons,info.left,info.right)+"\nРаспознано комбинаций: "+info.seq:
      info.nodes>0?"Контроллер найден, ожидание HID-отчётов. "+fallback:
      "HID: "+(info.error||"не подключён")+"\n"+fallback;
    this.changed();
  }
  private async configureInput() {
    const generation=++this.configGeneration;
    this.rawActive=false;
    try {
      const info=await withTimeout(configureRaw(this.choice,this.screenChoice),8000,"Нет ответа backend HID");
      if(this.disposed||generation!==this.configGeneration)return;
      this.rawSeq=info.seq||0;
      if(info.screen_result)this.applyScreenResult(info.screen_result,false);
      this.displayRaw(info);
    } catch(e) {if(!this.disposed){this.inputStatus="HID: "+String(e);this.changed();}}
  }
  private async pollRaw() {
    if(this.disposed||this.rawPolling||(this.choice==="off"&&this.screenChoice==="off"))return;
    this.rawPolling=true;
    try {
      const info=await withTimeout(getRawStatus(),5000,"Нет ответа backend HID");
      if(this.disposed||info.choice!==this.choice||info.screen_choice!==this.screenChoice)return;
      if(info.seq<this.rawSeq)this.rawSeq=info.seq;
      if(info.seq>this.rawSeq&&typeof info.age_ms==="number"&&info.age_ms<3000)this.receiveRaw(info.seq,info.choice);
      else if(info.seq>this.rawSeq)this.rawSeq=info.seq;
      if(info.screen_result)this.applyScreenResult(info.screen_result,typeof info.screen_result_age_ms==="number"&&info.screen_result_age_ms<15000);
      this.displayRaw(info);
    } catch(e) {
      this.rawActive=false;
      if(!this.disposed){this.inputStatus="HID: "+String(e)+"\nSteam Input: "+(this.available?"подключён":"недоступен"); this.changed();}
    } finally {this.rawPolling=false;}
  }
  private register() {
    if(this.disposed)return;
    try {
      const input=window.SteamClient?.Input;
      const register=input?.RegisterForControllerInputMessages;
      if(typeof register!=="function") throw new Error("Steam Input недоступен");
      const registration=register.call(input, (...args:unknown[])=>this.detector.accept(...args));
      if(typeof registration?.unregister!=="function") throw new Error("Нет подтверждения регистрации Steam Input");
      this.unregister=()=>registration.unregister();
      this.available=true;
      this.update("Горячая клавиша подключена.");
      return;
    } catch {}
    if(++this.attempts<12) this.retry=setTimeout(()=>this.register(),500);
    else this.update("Steam Input не подключён. Попробуй перезагрузить Steam или используй ручное сохранение.");
  }
  private toast(body:string,title="Steam Artwork Saver") {try {toaster.toast({title,body,showToast:true});} catch {}}
  async checkFolder(notify=false) {
    this.folderStatus="Проверка двух папок…";
    this.changed();
    try {
      const result=await withTimeout(folderCheck(),10000,"Decky backend не ответил за 10 секунд");
      const artwork=result.artwork;
      const screenshots=result.screenshots;
      const display=(label:string,reply:FolderReply|undefined,path:string)=>{
        return label+"\n"+(reply?.path||path)+"\n"+
          (reply?.ok?"Запись доступна · Файлов: "+(reply.count??0)+(reply.latest?"\nПоследний: "+reply.latest:""):
          "Ошибка: "+(reply?.error||result.error||"нет ответа для этой папки"));
      };
      this.folderStatus=display("Иллюстрации",artwork,"/home/deck/Pictures/Steam Artwork")+"\n\n"+
        display("Скриншоты",screenshots,"/home/deck/Pictures/Steam Screenshots");
      if(notify)this.toast(artwork?.ok&&screenshots?.ok?"Обе папки проверены, запись доступна.":"Проверка папок: есть ошибка. Подробности в Decky.");
    } catch(e) {
      this.folderStatus="Папки: "+String(e);
      if(notify)this.toast(this.folderStatus);
    }
    this.changed();
  }
  private async performSave(selected:Candidate) {
    this.update("Скачивание оригинала…");
    const result=await withTimeout(download(selected.url,selected.preview,selected.title||""),75000,"Decky backend не подтвердил запись за 75 секунд. Проверь папку.");
    if(this.disposed)return;
    if(!result.ok || !result.path || !result.size)throw new Error(result.error||"Запись файла не подтверждена");
    const msg="Сохранено ("+Math.round(result.size/1024)+" КБ): "+result.path;
    this.update(msg);
    this.toast(result.path.split("/").pop()||"Файл сохранён","Изображение сохранено");
    await this.checkFolder();
  }
  async saveSelected(selected:Candidate) {
    if(this.busy||this.disposed)return;
    this.busy=true;this.changed();
    try {await this.performSave(selected);}
    catch(e){const msg="Ошибка сохранения: "+String(e);this.update(msg);}
    finally{this.busy=false;this.changed();}
  }
  async saveOpened() {
    if(this.busy || this.disposed || this.choice==="off")return;
    const start=getMediaContext();
    this.contextDiagnostic="Последнее нажатие: "+start.detail;
    if(!start.scope){this.changed();return;} // No search, download or notification outside Steam Community media.
    this.busy=true;
    try {
      const {selected,detail}=await findArtwork(start.scope);
      this.searchDiagnostic=detail;
      this.changed();
      if(this.disposed)return;
      // Opening the Decky menu after a valid press must not cancel the save.
      // A genuine change of route or image still invalidates the result.
      if(getMediaContext(true).scope?.key!==start.scope.key){
        this.contextDiagnostic="Последнее нажатие: страница сменилась во время поиска";
        this.changed();return;
      }
      if(!selected) {
        this.contextDiagnostic="Последнее нажатие: "+start.detail+" · "+detail+" · большая картинка не найдена";
        this.changed();return; // A gallery without an open large image is also silent.
      }
      try {await this.performSave(selected);}
      catch(error){if(!this.disposed){const msg="Ошибка сохранения: "+String(error);this.update(msg);}}
    } catch(error) {
      if(!this.disposed&&getMediaContext(true).scope?.key===start.scope.key) {
        this.contextDiagnostic="Последнее нажатие: ошибка поиска — "+String(error);
        this.changed();
      }
    } finally {this.busy=false;this.changed();}
  }
  stop() {
    this.disposed=true;
    if(this.retry!==undefined)clearTimeout(this.retry);
    this.detector.reset();
    if(this.rawPoll!==undefined)clearInterval(this.rawPoll);
    if(this.rawEvent)try{removeEventListener("artwork_hotkey",this.rawEvent);}catch{}
    if(this.screenEvent)try{removeEventListener("artwork_screen_result",this.screenEvent);}catch{}
    void configureRaw("off","off").catch(()=>{});
    window.removeEventListener("blur", this.reset);
    try {this.unregister?.();} catch {}
    this.listeners.clear();
  }
}
