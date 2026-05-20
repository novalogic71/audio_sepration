declare module "waveform-playlist" {
  type PlaylistOptions = Record<string, unknown>;
  type EventEmitter = {
    emit: (event: string, ...args: unknown[]) => void;
    on: (event: string, callback: (...args: any[]) => void) => void;
  };

  export default function WaveformPlaylist(
    options: PlaylistOptions,
    eventEmitter?: EventEmitter,
  ): any;
}

declare module "event-emitter" {
  export default function EventEmitter(): {
    emit: (event: string, ...args: unknown[]) => void;
    on: (event: string, callback: (...args: any[]) => void) => void;
  };
}

declare module "waveform-playlist/styles/playlist.css";
