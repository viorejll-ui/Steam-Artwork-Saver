import type {Candidate} from "./scanner";
export type Shortcut = "triple_l5" | "double_l5" | "steam_r4" | "rear" | "sticks" | "off";
export const CHORDS: Record<Shortcut, readonly number[]> = { triple_l5: [], double_l5: [], steam_r4: [], rear: [32,33], sticks: [25,41], off: [] };
export const LABELS: Record<Shortcut, string> = { triple_l5:"L5 × 3", double_l5:"L5 × 2", steam_r4:"STEAM + R4", rear:"L5 + R5", sticks:"L3 + R3", off:"Выключено" };

// Do not guess Steam Input's system-button event IDs; new chords use HID.
export type ScreenShortcut = "triple_r5" | "double_r5" | "steam_l4" | "screen" | "off";
export const SCREEN_LABELS:Record<ScreenShortcut,string>={triple_r5:"R5 × 3",double_r5:"R5 × 2",steam_l4:"STEAM + L4",screen:"L4 + R4",off:"Выключено"};

export function chooseArtwork(items: Candidate[]): Candidate | null {
  // A portrait may fill most of the height but only a narrow part of the screen.
  const big=(x:Candidate)=>Number.isFinite(x.fraction) && (x.fraction>=0.10 ||
    (x.fraction>=0.055 && (x.heightShare??0)>=0.65 && (x.widthShare??0)>=0.085));
  const viable=items.filter(big).sort((a,b)=>b.fraction-a.fraction);
  if (!viable.length)return null;

  // If a responsive IMG sits on top of a background or link for the same
  // display rectangle, the IMG's currentSrc is the picture actually rendered.
  const candidates=viable.filter(x=>!(x.kind==="background"||x.kind==="link")||!viable.some(y=>
    y.kind==="img" && typeof x.cx==="number" && typeof x.cy==="number" &&
    Math.abs(x.cx-(y.cx??-2))<0.035 && Math.abs(x.cy-(y.cy??-2))<0.035 &&
    y.fraction>=x.fraction*0.8 && y.fraction<=x.fraction*1.25));
  if(!candidates.length)return null;
  const centered=(x:Candidate)=>Math.abs((x.cx??0.5)-0.5)<=0.36 && Math.abs((x.cy??0.5)-0.5)<=0.35;
  const full=(x:Candidate)=>centered(x)&&((x.heightShare??0)>=0.61||(x.widthShare??0)>=0.70);
  const dominant=(list:Candidate[],ratio=1.6)=>list.length>0&&(list.length===1||list[0].fraction>=list[1].fraction*ratio)?list[0]:null;
  // Prefer known fullscreen/dialog content over a gallery behind it.
  const modal=candidates.filter(x=>x.modal && (full(x)||x.fraction>=0.15));
  const chosenModal=dominant(modal,1.25);
  if(chosenModal)return chosenModal;
  if(modal.length>1)return null;
  const foreground=candidates.filter(x=>full(x)&&(x.foreground??0)>=0.55);
  const chosenForeground=dominant(foreground,1.20);
  if(chosenForeground)return chosenForeground;
  const direct=dominant(candidates);
  if(direct)return direct;
  // When Steam's hit test sees a transparent overlay rather than the IMG,
  // geometry still distinguishes a single tall/large picture from thumbnails.
  const fullSize=candidates.filter(full);
  const chosenFull=dominant(fullSize,1.25);
  if(chosenFull)return chosenFull;
  return null; // Two genuinely comparable artworks: do not download at random.
}

type Held = { buttons: Map<number, number>; fired: boolean };
export class ChordDetector {
  private states = new Map<number, Held>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private choice: Shortcut;
  constructor(choice: Shortcut, private fire: () => void, private waitMs = 450) { this.choice = choice; }
  setChoice(choice: Shortcut) { this.choice = choice; this.reset(); }
  reset() { if (this.timer !== null) clearTimeout(this.timer); this.timer = null; this.states.clear(); }
  event(controller: number, button: number, pressed: boolean) {
    const chord = CHORDS[this.choice];
    if (!Number.isInteger(controller) || !chord.includes(button) || !chord.length) return;
    let state = this.states.get(controller);
    if (!state) {state = {buttons: new Map(), fired: false}; this.states.set(controller,state);}
    if (pressed) {
      // Repeated messages do not reset the initial timestamp.
      if (!state.buttons.has(button)) state.buttons.set(button, Date.now());
    } else {
      state.buttons.delete(button);
      if (this.timer !== null) {clearTimeout(this.timer); this.timer = null;}
      // Both buttons must be released before another download.
      if (!state.buttons.size) {this.states.delete(controller);}
      return;
    }
    if (!chord.every(b => state!.buttons.has(b)) || state.fired || this.timer !== null) return;
    const times = chord.map(b => state!.buttons.get(b)!);
    // Stale press from a focus change can't combine with a new press.
    if (Math.max(...times)-Math.min(...times) > 1000) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      if (!state!.fired && chord.every(b => state!.buttons.has(b))) {state!.fired = true;this.fire();}
    }, this.waitMs);
  }
  accept(...args: unknown[]) {
    const parse = (a: unknown[]) => {
      if (typeof a[0] !== "number" || typeof a[1] !== "number" ||
          !(typeof a[2] === "boolean" || a[2] === 0 || a[2] === 1)) return;
      this.event(a[0], a[1], Boolean(a[2]));
    };
    if (typeof args[0] === "number") parse(args);
    else if (Array.isArray(args[0])) {
      if (typeof args[0][0] === "number") parse(args[0]);
      else for (const v of args[0]) if (Array.isArray(v)) parse(v);
    }
  }
}
