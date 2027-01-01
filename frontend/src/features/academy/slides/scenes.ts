import { CNC_SCENES } from "./scenesCnc";
import { FDM_SCENES } from "./scenesFdm";
import { LASER_SCENES } from "./scenesLaser";
import { NOTIFY_SCENES } from "./scenesNotify";
import { SCAN_SCENES } from "./scenesScan";
import { THING_SCENES } from "./scenesThings";

export const SCENES = { ...CNC_SCENES, ...LASER_SCENES, ...FDM_SCENES, ...THING_SCENES, ...SCAN_SCENES, ...NOTIFY_SCENES };
export type SceneName = keyof typeof SCENES;
