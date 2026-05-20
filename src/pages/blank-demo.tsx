import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import EventEmitter from "event-emitter";
import WaveformPlaylist from "waveform-playlist";
import "waveform-playlist/styles/playlist.css";
import {
  CheckCircle2,
  ChevronDown,
  Clock3,
  FileText,
  GripVertical,
  Library,
  ListMusic,
  Loader2,
  Pause,
  Play,
  Plus,
  Upload,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Volume2,
  Wand2,
  Waves,
  XCircle,
} from "lucide-react";
import { cn } from "@/lib/utils";

type JobStatus = {
  status: "processing" | "done" | "error";
  step: string;
  error?: string;
};

type TrackType = "combined" | "vocals" | "instrumental" | "drums" | "bass" | "other";

type Song = {
  id: string;
  title: string;
  folder: string;
  duration: string;
  stems: TrackType[];
  sourceFile?: string;
  transcriptPath?: string;
};

type TranscriptWord = {
  start: number;
  end: number;
  word: string;
  speaker: string;
};

type TranscriptSegment = {
  start: number;
  end: number;
  speaker: string;
  text: string;
  words?: TranscriptWord[];
};

type Transcript = {
  audio: string;
  language: string;
  segments: TranscriptSegment[];
};

type View = "library" | "queue" | "notes" | "stems";

const filters = ["All", "Vocals", "Instrumental", "Transcript"];

export default function BlankDemo() {
  const [songs, setSongs] = useState<Song[]>([]);
  const [jobs, setJobs] = useState<Record<string, JobStatus>>({});
  const [expandedSongId, setExpandedSongId] = useState<string | null>(null);
  const [view, setView] = useState<View>("library");
  const [queue, setQueue] = useState<Song[]>([]);
  const [notes, setNotes] = useState(() => localStorage.getItem("mix-notes") ?? "");
  const [query, setQuery] = useState("");

  const fetchSongs = () =>
    fetch("/api/songs")
      .then((r) => r.json())
      .then((data: Song[]) => setSongs(data))
      .catch(() => {});

  useEffect(() => {
    fetchSongs();
  }, []);

  useEffect(() => {
    localStorage.setItem("mix-notes", notes);
  }, [notes]);

  // Poll job status; refresh songs when a job finishes
  useEffect(() => {
    let prev: Record<string, JobStatus> = {};

    const poll = () => {
      fetch("/api/process/status")
        .then((r) => r.json())
        .then((data: Record<string, JobStatus>) => {
          setJobs(data);
          // Refetch songs whenever a job transitions to done/error
          for (const [folder, job] of Object.entries(data)) {
            if (
              (job.status === "done" || job.status === "error") &&
              prev[folder]?.status === "processing"
            ) {
              fetchSongs();
            }
          }
          prev = data;
        })
        .catch(() => {});
    };

    poll();
    const id = setInterval(poll, 5000);
    return () => clearInterval(id);
  }, []);

  const filteredSongs = useMemo(() => {
    const search = query.trim().toLowerCase();
    if (!search) return songs;
    return songs.filter((song) =>
      song.title.toLowerCase().includes(search),
    );
  }, [query, songs]);


  return (
    <main className="min-h-screen bg-[#f7f6f1] text-[#171714]">
      <div className="flex min-h-screen flex-col md:flex-row">
        <aside className="border-b border-[#dedbd0] bg-[#20231f] text-white md:min-h-screen md:w-72 md:border-b-0 md:border-r md:border-[#2f342e]">
          <div className="flex h-full flex-col px-5 py-5 md:px-6 md:py-7">
            <div className="flex items-center gap-3">
              <div className="flex size-10 items-center justify-center rounded-lg bg-[#d7ff63] text-[#171714]">
                <Waves className="size-5" />
              </div>
              <div>
                <p className="text-sm font-medium leading-none text-[#d7ff63]">
                  Logic
                </p>
                <h1 className="mt-1 text-xl font-semibold leading-none">
                  Sessions
                </h1>
              </div>
            </div>

            <div className="mt-6 grid grid-cols-3 gap-2 md:grid-cols-1">
              <SidebarMetric label="Songs" value={songs.length.toString().padStart(2, "0")} />
              <SidebarMetric label="Stems" value={songs.reduce((n, s) => n + s.stems.length, 0).toString().padStart(2, "0")} />
              <SidebarMetric label="Transcripts" value={songs.filter((s) => s.transcriptPath).length.toString().padStart(2, "0")} />
            </div>

            <nav className="mt-6 hidden space-y-1 md:block">
              <SidebarLink active={view === "library"} icon={Library} label="Library" onClick={() => setView("library")} />
              <SidebarLink active={view === "queue"} icon={ListMusic} label="Session Queue" onClick={() => setView("queue")} />
              <SidebarLink active={view === "notes"} icon={Sparkles} label="Mix Notes" onClick={() => setView("notes")} />
              <SidebarLink active={view === "stems"} icon={SlidersHorizontal} label="Stem Tools" onClick={() => setView("stems")} />
            </nav>
          </div>
        </aside>

        <section className="min-w-0 flex-1">
          {view === "library" && (
            <LibraryView
              songs={filteredSongs}
              jobs={jobs}
              query={query}
              setQuery={setQuery}
              expandedSongId={expandedSongId}
              setExpandedSongId={setExpandedSongId}
              onRefreshSongs={fetchSongs}
              onAddToQueue={(song) =>
                setQueue((q) => q.find((s) => s.id === song.id) ? q : [...q, song])
              }
            />
          )}
          {view === "queue" && (
            <QueueView
              queue={queue}
              setQueue={setQueue}
              onGoToLibrary={() => setView("library")}
            />
          )}
          {view === "notes" && (
            <NotesView notes={notes} setNotes={setNotes} />
          )}
          {view === "stems" && (
            <StemToolsView songs={songs} jobs={jobs} />
          )}
        </section>
      </div>
    </main>
  );
}

// ---------------------------------------------------------------------------
// View: Library
// ---------------------------------------------------------------------------
function LibraryView({
  songs,
  jobs,
  query,
  setQuery,
  expandedSongId,
  setExpandedSongId,
  onRefreshSongs,
  onAddToQueue,
}: {
  songs: Song[];
  jobs: Record<string, JobStatus>;
  query: string;
  setQuery: (q: string) => void;
  expandedSongId: string | null;
  setExpandedSongId: (fn: (prev: string | null) => string | null) => void;
  onRefreshSongs: () => Promise<void>;
  onAddToQueue: (song: Song) => void;
}) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");

  const uploadFile = async (file: File) => {
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    const ALL_AUDIO_FORMATS = ["wav", "wave", "aiff", "aif", "mp3", "mpeg", "wma", "m4a", "aac", "flac", "ogg", "opus", "webm", "ac3", "amr"];
      if (!ALL_AUDIO_FORMATS.includes(ext)) {
      setUploadError("All major audio formats supported.");
      return;
    }

    setUploadError("");
    setIsUploading(true);
    try {
      const res = await fetch("/api/upload", {
        method: "POST",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          "X-File-Name": file.name,
        },
        body: file,
      });

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.reason || "Upload failed");
      }

      await onRefreshSongs();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  return (
    <>
      <header className="border-b border-[#dedbd0] bg-[#fbfaf6]/90 px-4 py-4 backdrop-blur md:px-8 md:py-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <p className="text-sm font-medium text-[#66705f]">Song Library</p>
            <h2 className="mt-1 text-3xl font-semibold tracking-normal md:text-4xl">
              Session stems and drafts
            </h2>
          </div>
          <div className="flex w-full flex-col gap-3 lg:w-auto">
            <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center lg:w-auto">
              <label className="flex h-11 w-full items-center gap-3 rounded-lg border border-[#d8d4c8] bg-white px-3 text-sm text-[#66705f] shadow-sm lg:w-80">
                <Search className="size-4 shrink-0" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="min-w-0 flex-1 bg-transparent text-[#171714] outline-none placeholder:text-[#8d9288]"
                  placeholder="Search songs"
                  type="search"
                />
              </label>

              <input
                ref={fileInputRef}
                type="file"
                accept=".wav,.wave,.aiff,.aif,.mp3,.mpeg,.wma,.m4a,.aac,.flac,.ogg,.opus,.webm,.ac3,.amr,audio/*"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void uploadFile(file);
                }}
              />
              <button
                type="button"
                disabled={isUploading}
                onClick={() => fileInputRef.current?.click()}
                className={cn(
                  "inline-flex h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium transition",
                  isUploading
                    ? "cursor-not-allowed bg-[#efede5] text-[#8d9288]"
                    : "bg-[#20231f] text-white hover:bg-[#2f342e]",
                )}
              >
                {isUploading ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Upload className="size-4" />
                )}
                {isUploading ? "Uploading..." : "Upload Song"}
              </button>
            </div>
            {uploadError && (
              <p className="text-sm text-[#8a4f38]">{uploadError}</p>
            )}
          </div>
        </div>
      </header>

      <div className="px-4 py-4 md:px-8 md:py-7">
        <div className="hidden overflow-hidden rounded-lg border border-[#d8d4c8] bg-white shadow-sm md:block">
          <table className="w-full border-collapse text-left">
            <thead className="bg-[#efede5] text-xs uppercase tracking-[0.08em] text-[#6c7465]">
              <tr>
                <th className="px-5 py-4 font-semibold">Song</th>
                <th className="px-5 py-4 font-semibold">Stems</th>
                <th className="px-5 py-4 text-right font-semibold">Length</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ebe8de]">
              {songs.map((song) => {
                const isExpanded = song.id === expandedSongId;
                const job = jobs[song.id];
                return (
                  <Fragment key={song.id}>
                    <tr
                      className={cn(
                        "cursor-pointer transition hover:bg-[#faf9f4]",
                        isExpanded && "bg-[#f5f3eb]",
                      )}
                      onClick={() =>
                        setExpandedSongId((prev) =>
                          prev === song.id ? null : song.id,
                        )
                      }
                    >
                      <td className="px-5 py-4">
                        <div className="flex items-center gap-3">
                          <button
                            className="flex size-8 items-center justify-center rounded-lg border border-[#d8d4c8] bg-white text-[#3d4339]"
                            type="button"
                          >
                            <ChevronDown
                              className={cn(
                                "size-4 transition",
                                isExpanded && "rotate-180",
                              )}
                            />
                          </button>
                          <div>
                            <p className="font-semibold">{song.title}</p>
                            {job?.status === "processing" && (
                              <p className="mt-0.5 flex items-center gap-1 text-xs text-[#66705f]">
                                <Loader2 className="size-3 animate-spin" />
                                {job.step}
                              </p>
                            )}
                            {job?.status === "error" && (
                              <p className="mt-0.5 text-xs text-[#8a4f38]">
                                {job.error ?? "Processing failed"}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-5 py-4">
                        <StemBadges stems={song.stems} />
                      </td>
                      <td className="px-5 py-4 text-right text-sm">
                        <div className="flex items-center justify-end gap-2">
                          {song.duration}
                          <button
                            type="button"
                            title="Add to queue"
                            onClick={(e) => { e.stopPropagation(); onAddToQueue(song); }}
                            className="rounded p-1 text-[#8d9288] transition hover:text-[#171714]"
                          >
                            <Plus className="size-4" />
                          </button>
                          <ProcessButton song={song} job={job} />
                        </div>
                      </td>
                    </tr>
                    {isExpanded && (
                      <tr>
                        <td className="bg-[#fbfaf6] px-5 py-5" colSpan={3}>
                          <ExpandedSongContent song={song} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="space-y-3 md:hidden">
          {songs.map((song) => {
            const isExpanded = song.id === expandedSongId;
            return (
              <article
                key={song.id}
                className="overflow-hidden rounded-lg border border-[#d8d4c8] bg-white shadow-sm"
              >
                <button
                  className="flex w-full items-center justify-between gap-3 px-4 py-4 text-left"
                  onClick={() =>
                    setExpandedSongId((prev) =>
                      prev === song.id ? null : song.id,
                    )
                  }
                  type="button"
                >
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{song.title}</p>
                    <p className="mt-1 text-xs text-[#697164]">{song.duration}</p>
                  </div>
                  <ChevronDown
                    className={cn(
                      "size-5 shrink-0 text-[#596154] transition",
                      isExpanded && "rotate-180",
                    )}
                  />
                </button>
                {isExpanded && (
                  <div className="border-t border-[#ebe8de] bg-[#fbfaf6] p-4">
                    <ExpandedSongContent song={song} />
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// View: Session Queue
// ---------------------------------------------------------------------------
function QueueView({
  queue,
  setQueue,
  onGoToLibrary,
}: {
  queue: Song[];
  setQueue: (fn: (q: Song[]) => Song[]) => void;
  onGoToLibrary: () => void;
}) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const remove = (id: string) =>
    setQueue((q) => q.filter((s) => s.id !== id));

  const move = (from: number, to: number) =>
    setQueue((q) => {
      const next = [...q];
      const [item] = next.splice(from, 1);
      next.splice(to, 0, item);
      return next;
    });

  return (
    <>
      <header className="border-b border-[#dedbd0] bg-[#fbfaf6]/90 px-4 py-4 backdrop-blur md:px-8 md:py-6">
        <p className="text-sm font-medium text-[#66705f]">Session Queue</p>
        <h2 className="mt-1 text-3xl font-semibold tracking-normal md:text-4xl">
          Play queue
        </h2>
      </header>

      <div className="px-4 py-4 md:px-8 md:py-7">
        {queue.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#d8d4c8] bg-white py-16 text-center">
            <ListMusic className="size-8 text-[#8d9288]" />
            <p className="mt-3 font-medium text-[#343a30]">Queue is empty</p>
            <p className="mt-1 text-sm text-[#8d9288]">
              Add songs from the{" "}
              <button
                type="button"
                className="underline hover:text-[#171714]"
                onClick={onGoToLibrary}
              >
                Library
              </button>
            </p>
          </div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-[#d8d4c8] bg-white shadow-sm">
            {queue.map((song, index) => (
              <Fragment key={song.id}>
                <div
                  className={cn(
                    "flex items-center gap-3 border-b border-[#ebe8de] px-4 py-3 last:border-b-0",
                    expandedId === song.id && "bg-[#f5f3eb]",
                  )}
                >
                  <span className="w-5 text-center text-xs text-[#8d9288]">
                    {index + 1}
                  </span>
                  <div className="flex flex-col gap-1">
                    <button
                      type="button"
                      disabled={index === 0}
                      onClick={() => move(index, index - 1)}
                      className="text-[#8d9288] hover:text-[#171714] disabled:opacity-30"
                    >
                      <GripVertical className="size-3" />
                    </button>
                    <button
                      type="button"
                      disabled={index === queue.length - 1}
                      onClick={() => move(index, index + 1)}
                      className="text-[#8d9288] hover:text-[#171714] disabled:opacity-30"
                    >
                      <GripVertical className="size-3 rotate-180" />
                    </button>
                  </div>
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left"
                    onClick={() =>
                      setExpandedId((prev) =>
                        prev === song.id ? null : song.id,
                      )
                    }
                  >
                    <p className="font-medium">{song.title}</p>
                    <p className="text-xs text-[#8d9288]">{song.duration}</p>
                  </button>
                  <button
                    type="button"
                    onClick={() => remove(song.id)}
                    className="shrink-0 rounded p-1 text-[#8d9288] transition hover:text-[#8a4f38]"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </div>
                {expandedId === song.id && (
                  <div className="border-b border-[#ebe8de] bg-[#fbfaf6] px-5 py-5 last:border-b-0">
                    <ExpandedSongContent song={song} />
                  </div>
                )}
              </Fragment>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// View: Mix Notes
// ---------------------------------------------------------------------------
function NotesView({
  notes,
  setNotes,
}: {
  notes: string;
  setNotes: (n: string) => void;
}) {
  return (
    <>
      <header className="border-b border-[#dedbd0] bg-[#fbfaf6]/90 px-4 py-4 backdrop-blur md:px-8 md:py-6">
        <p className="text-sm font-medium text-[#66705f]">Mix Notes</p>
        <h2 className="mt-1 text-3xl font-semibold tracking-normal md:text-4xl">
          Session notes
        </h2>
      </header>

      <div className="px-4 py-4 md:px-8 md:py-7">
        <textarea
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Key, tempo ideas, mix decisions, references, to-dos..."
          className="h-[calc(100vh-14rem)] w-full resize-none rounded-lg border border-[#d8d4c8] bg-white p-5 text-sm leading-7 text-[#171714] outline-none placeholder:text-[#8d9288] focus:border-[#20231f]"
        />
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// View: Stem Tools
// ---------------------------------------------------------------------------
const DEMUCS_MODELS = [
  { value: "htdemucs",    label: "htdemucs",    desc: "Balanced" },
  { value: "htdemucs_ft", label: "htdemucs_ft", desc: "Best vocals" },
  { value: "mdx",         label: "mdx",         desc: "Fast" },
  { value: "mdx_extra",   label: "mdx_extra",   desc: "High quality" },
  { value: "mdx_extra_q", label: "mdx_extra_q", desc: "Max quality" },
];

const TWO_STEM_COLS: { key: TrackType; label: string }[] = [
  { key: "combined",     label: "Combined" },
  { key: "vocals",       label: "Vocals" },
  { key: "instrumental", label: "Instrumental" },
];

const ALL_STEM_COLS: { key: TrackType; label: string }[] = [
  { key: "combined", label: "Combined" },
  { key: "vocals",   label: "Vocals" },
  { key: "drums",    label: "Drums" },
  { key: "bass",     label: "Bass" },
  { key: "other",    label: "Other" },
];

type StemMode = "two" | "all";

type SongOpts = { model: string; stemMode: StemMode; transcribe: boolean };

function StemToolsView({
  songs,
  jobs,
}: {
  songs: Song[];
  jobs: Record<string, JobStatus>;
}) {
  const [globalModel, setGlobalModel]     = useState("htdemucs_ft");
  const [globalStemMode, setGlobalStemMode] = useState<StemMode>("two");
  const [globalTranscribe, setGlobalTranscribe] = useState(true);
  const [perSong, setPerSong]             = useState<Record<string, SongOpts>>({});
  const [openLogFolder, setOpenLogFolder] = useState<string | null>(null);
  const [logLines, setLogLines] = useState<string[]>([]);
  const [logLoading, setLogLoading] = useState(false);

  const optsFor = (folder: string): SongOpts =>
    perSong[folder] ?? { model: globalModel, stemMode: globalStemMode, transcribe: globalTranscribe };

  const setOpt = <K extends keyof SongOpts>(folder: string, key: K, val: SongOpts[K]) =>
    setPerSong((prev) => ({
      ...prev,
      [folder]: { ...optsFor(folder), [key]: val },
    }));

  const stemCols = globalStemMode === "all" ? ALL_STEM_COLS : TWO_STEM_COLS;

  useEffect(() => {
    if (!openLogFolder) return;

    let cancelled = false;
    const poll = async () => {
      setLogLoading(true);
      try {
        const res = await fetch(`/api/process/logs/${openLogFolder}`);
        const data = await res.json();
        if (!cancelled) setLogLines(Array.isArray(data.logs) ? data.logs : []);
      } catch {
        if (!cancelled) setLogLines(["Failed to load logs."]);
      } finally {
        if (!cancelled) setLogLoading(false);
      }
    };

    poll();
    const id = setInterval(poll, 3000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [openLogFolder]);

  return (
    <>
      <header className="border-b border-[#dedbd0] bg-[#fbfaf6]/90 px-4 py-4 backdrop-blur md:px-8 md:py-6">
        <p className="text-sm font-medium text-[#66705f]">Stem Tools</p>
        <h2 className="mt-1 text-3xl font-semibold tracking-normal md:text-4xl">
          Processing
        </h2>

        {/* Global defaults */}
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <span className="text-xs font-medium text-[#697164]">Defaults:</span>

          <select
            value={globalModel}
            onChange={(e) => setGlobalModel(e.target.value)}
            className="h-8 rounded-md border border-[#d8d4c8] bg-white px-2 text-xs text-[#171714] outline-none focus:border-[#20231f]"
          >
            {DEMUCS_MODELS.map((m) => (
              <option key={m.value} value={m.value}>{m.label} — {m.desc}</option>
            ))}
          </select>

          <div className="inline-flex rounded-md border border-[#d8d4c8] bg-white">
            {(["two", "all"] as StemMode[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setGlobalStemMode(mode)}
                className={cn(
                  "h-8 px-3 text-xs font-medium transition first:rounded-l-md last:rounded-r-md",
                  globalStemMode === mode
                    ? "bg-[#20231f] text-white"
                    : "text-[#555d50] hover:bg-[#efede5]",
                )}
              >
                {mode === "two" ? "Vocals + Instrumental" : "All 4 stems"}
              </button>
            ))}
          </div>

          <label className="flex items-center gap-1.5 text-xs text-[#555d50]">
            <input
              type="checkbox"
              checked={globalTranscribe}
              onChange={(e) => setGlobalTranscribe(e.target.checked)}
              className="accent-[#20231f]"
            />
            Transcribe
          </label>
        </div>
      </header>

      <div className="px-4 py-4 md:px-8 md:py-7">
        <div className="overflow-x-auto rounded-lg border border-[#d8d4c8] bg-white shadow-sm">
          <table className="w-full border-collapse text-left">
            <thead className="bg-[#efede5] text-xs uppercase tracking-[0.08em] text-[#6c7465]">
              <tr>
                <th className="px-5 py-4 font-semibold">Song</th>
                {stemCols.map(({ label }) => (
                  <th key={label} className="px-4 py-4 text-center font-semibold">{label}</th>
                ))}
                <th className="px-4 py-4 text-center font-semibold">Transcript</th>
                <th className="px-5 py-4 font-semibold">Options</th>
                <th className="px-5 py-4 text-center font-semibold">Logs</th>
                <th className="px-5 py-4 text-right font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ebe8de]">
              {songs.map((song) => {
                const job  = jobs[song.id];
                const opts = optsFor(song.folder);
                const cols = opts.stemMode === "all" ? ALL_STEM_COLS : TWO_STEM_COLS;

                return (
                  <Fragment key={song.id}>
                  <tr className="hover:bg-[#faf9f4]">
                    <td className="px-5 py-4">
                      <p className="font-medium">{song.title}</p>
                      {job?.status === "processing" && (
                        <p className="mt-0.5 flex items-center gap-1 text-xs text-[#66705f]">
                          <Loader2 className="size-3 animate-spin" />
                          {job.step}
                        </p>
                      )}
                      {job?.status === "error" && (
                        <p className="mt-0.5 text-xs text-[#8a4f38]">
                          {job.error ?? "Failed"}
                        </p>
                      )}
                    </td>

                    {cols.map(({ key }) => (
                      <td key={key} className="px-4 py-4 text-center">
                        <StemCheck present={song.stems.includes(key)} />
                      </td>
                    ))}

                    <td className="px-4 py-4 text-center">
                      <StemCheck present={!!song.transcriptPath} />
                    </td>

                    {/* Per-song overrides */}
                    <td className="px-5 py-4">
                      <div className="flex flex-col gap-1.5">
                        <select
                          value={opts.model}
                          onChange={(e) => setOpt(song.folder, "model", e.target.value)}
                          className="h-7 rounded border border-[#d8d4c8] bg-white px-1.5 text-xs text-[#171714] outline-none"
                        >
                          {DEMUCS_MODELS.map((m) => (
                            <option key={m.value} value={m.value}>{m.label}</option>
                          ))}
                        </select>
                        <div className="flex gap-1">
                          {(["two", "all"] as StemMode[]).map((mode) => (
                            <button
                              key={mode}
                              type="button"
                              onClick={() => setOpt(song.folder, "stemMode", mode)}
                              className={cn(
                                "rounded px-1.5 py-0.5 text-xs font-medium transition",
                                opts.stemMode === mode
                                  ? "bg-[#20231f] text-white"
                                  : "border border-[#d8d4c8] text-[#555d50] hover:bg-[#efede5]",
                              )}
                            >
                              {mode === "two" ? "2-stem" : "4-stem"}
                            </button>
                          ))}
                          <label className="flex items-center gap-1 text-xs text-[#555d50]">
                            <input
                              type="checkbox"
                              checked={opts.transcribe}
                              onChange={(e) => setOpt(song.folder, "transcribe", e.target.checked)}
                              className="accent-[#20231f]"
                            />
                            Tx
                          </label>
                        </div>
                      </div>
                    </td>

                    <td className="px-5 py-4 text-center">
                      <button
                        type="button"
                        onClick={() =>
                          setOpenLogFolder((prev) =>
                            prev === song.folder ? null : song.folder,
                          )
                        }
                        className={cn(
                          "rounded-md border px-2.5 py-1 text-xs font-medium transition",
                          openLogFolder === song.folder
                            ? "border-[#20231f] bg-[#20231f] text-white"
                            : "border-[#d8d4c8] text-[#555d50] hover:bg-[#efede5]",
                        )}
                      >
                        {openLogFolder === song.folder ? "Hide" : "View"}
                      </button>
                    </td>

                    <td className="px-5 py-4 text-right">
                      <ProcessButton song={song} job={job} opts={opts} />
                    </td>
                  </tr>
                  {openLogFolder === song.folder && (
                    <tr className="bg-[#fbfaf6]">
                      <td className="px-5 py-4" colSpan={stemCols.length + 5}>
                        <div className="rounded-md border border-[#d8d4c8] bg-[#1b1e1a] p-3 text-xs text-[#d9dfd2]">
                          <div className="mb-2 flex items-center justify-between">
                            <span className="font-medium text-white">
                              Pipeline log: {song.title}
                            </span>
                            {logLoading && (
                              <span className="inline-flex items-center gap-1 text-[#a8b39e]">
                                <Loader2 className="size-3 animate-spin" />
                                updating
                              </span>
                            )}
                          </div>
                          <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words leading-5">
                            {logLines.length ? logLines.join("\n") : "No logs yet."}
                          </pre>
                        </div>
                      </td>
                    </tr>
                  )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function StemCheck({ present }: { present: boolean }) {
  return present ? (
    <CheckCircle2 className="mx-auto size-4 text-[#66705f]" />
  ) : (
    <XCircle className="mx-auto size-4 text-[#d8d4c8]" />
  );
}

function StatusPill({ label, done }: { label: string; done: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium",
        done
          ? "bg-[#d7ff63]/40 text-[#3d4a1f]"
          : "bg-[#f5f3eb] text-[#8d9288]",
      )}
    >
      {done ? <CheckCircle2 className="size-3" /> : <XCircle className="size-3" />}
      {label}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Sidebar helpers
// ---------------------------------------------------------------------------
function SidebarMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.04] p-3">
      <p className="text-xl font-semibold leading-none">{value}</p>
      <p className="mt-1 text-xs text-white/58">{label}</p>
    </div>
  );
}

function SidebarLink({
  active,
  icon: Icon,
  label,
  onClick,
}: {
  active?: boolean;
  icon: typeof Library;
  label: string;
  onClick?: () => void;
}) {
  return (
    <button
      className={cn(
        "flex h-10 w-full items-center gap-3 rounded-lg px-3 text-sm font-medium transition",
        active
          ? "bg-[#d7ff63] text-[#171714]"
          : "text-white/68 hover:bg-white/[0.06] hover:text-white",
      )}
      type="button"
      onClick={onClick}
    >
      <Icon className="size-4" />
      {label}
    </button>
  );
}

function StemBadges({ stems }: { stems: TrackType[] }) {
  if (!stems.length) {
    return (
      <span className="rounded-md border border-[#d8d4c8] bg-[#fbfaf6] px-2 py-1 text-xs font-medium text-[#8d9288]">
        none
      </span>
    );
  }

  return (
    <div className="flex flex-wrap gap-2">
      {stems.map((stem) => (
        <span
          key={stem}
          className="rounded-md border border-[#d8d4c8] bg-[#fbfaf6] px-2 py-1 text-xs font-medium capitalize text-[#555d50]"
        >
          {stem}
        </span>
      ))}
    </div>
  );
}

function ExpandedSongContent({ song }: { song: Song }) {
  if (!song.stems.length) {
    return (
      <div className="rounded-lg border border-[#d8d4c8] bg-white p-4 text-sm text-[#697164]">
        No stems yet for this song. Run processing from Stem Tools to generate stems and transcript.
      </div>
    );
  }

  return <MiniPlayer song={song} />;
}

const STEM_CONFIG: Record<TrackType, { src: string; name: string; customClass: string }> = {
  combined:     { src: "combined.wav",  name: "Combined",     customClass: "combined" },
  vocals:       { src: "vocals.wav",    name: "Vocals",       customClass: "vocals" },
  instrumental: { src: "no_vocals.wav", name: "Instrumental", customClass: "instrumental" },
  drums:        { src: "drums.wav",     name: "Drums",        customClass: "drums" },
  bass:         { src: "bass.wav",      name: "Bass",         customClass: "bass" },
  other:        { src: "other.wav",     name: "Other",        customClass: "other" },
};

function MiniPlayer({ song }: { song: Song }) {
  const defaultTrack: TrackType = song.stems.includes("combined")
    ? "combined"
    : song.stems[0] ?? "vocals";

  const [selectedTrack, setSelectedTrack] = useState<TrackType>(defaultTrack);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  const playlistContainerRef = useRef<HTMLDivElement>(null);
  const playlistRef = useRef<any>(null);
  const playlistEmitterRef = useRef<any>(null);
  const [isWaveformReady, setIsWaveformReady] = useState(false);
  const [waveformError, setWaveformError] = useState(false);

  useEffect(() => {
    const container = playlistContainerRef.current;
    if (!container) return;

    let isMounted = true;
    container.innerHTML = "";
    setIsWaveformReady(false);
    setWaveformError(false);
    setIsPlaying(false);
    setCurrentTime(0);
    setDuration(0);

    const emitter = EventEmitter();
    const audioContext = new (window.AudioContext ||
      (window as any).webkitAudioContext)();
    const playlist = WaveformPlaylist(
      {
        ac: audioContext,
        container,
        samplesPerPixel: 8192,
        sampleRate: audioContext.sampleRate,
        mono: true,
        waveHeight: 54,
        timescale: true,
        state: "cursor",
        seekStyle: "line",
        isAutomaticScroll: true,
        controls: {
          show: true,
          width: 112,
          widgets: {
            muteOrSolo: false,
            volume: false,
            stereoPan: false,
            collapse: false,
            remove: false,
          },
        },
        colors: {
          waveOutlineColor: "#f2f0e8",
          timeColor: "#687060",
          fadeColor: "#20231f",
        },
        barWidth: 2,
        barGap: 1,
        zoomLevels: [2048, 4096, 8192],
      },
      emitter,
    );

    playlistRef.current = playlist;
    playlistEmitterRef.current = emitter;

    emitter.on("timeupdate", (playbackPosition: number) => {
      if (isMounted) setCurrentTime(playbackPosition);
    });
    emitter.on("finished", () => {
      if (isMounted) setIsPlaying(false);
    });
    emitter.on("audiosourceserror", () => {
      if (!isMounted) return;
      setWaveformError(true);
      setIsWaveformReady(false);
    });

    // Load only the selected track — avoids decoding all stems into AudioContext memory
    const tracks = [{
      src: `/sessions/${song.folder}/${STEM_CONFIG[selectedTrack].src}`,
      name: STEM_CONFIG[selectedTrack].name,
      gain: 1,
      customClass: STEM_CONFIG[selectedTrack].customClass,
    }];

    playlist.load(tracks).then(() => {
      if (!isMounted) return;
      setDuration(playlist.duration || 0);
      setIsWaveformReady(true);
    });

    return () => {
      isMounted = false;
      emitter.emit("pause");
      playlistRef.current = null;
      playlistEmitterRef.current = null;
      audioContext.close();
      container.innerHTML = "";
    };
  }, [song.id, selectedTrack]);

  const switchTrack = (nextTrack: TrackType) => {
    if (nextTrack === selectedTrack) return;
    setIsPlaying(false);
    setCurrentTime(0);
    setSelectedTrack(nextTrack);
  };

  const togglePlayback = async () => {
    const playlist = playlistRef.current;
    const emitter = playlistEmitterRef.current;
    if (!playlist || !emitter || !isWaveformReady) return;

    if (playlist.isPlaying()) {
      emitter.emit("pause");
      setIsPlaying(false);
    } else {
      const audioContext = playlist.getAudioContext?.();
      await audioContext?.resume?.();
      emitter.emit("play", currentTime);
      setIsPlaying(true);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="min-w-0">
        <div className="min-w-0">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="truncate text-lg font-semibold">{song.title}</p>
              <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-[#66705f]">
                <span className="inline-flex items-center gap-1.5">
                  <Clock3 className="size-4" />
                  {song.duration}
                </span>
              </div>
            </div>

            <div className="inline-flex w-fit rounded-lg border border-[#d8d4c8] bg-white p-1">
              {song.stems.map((stem) => (
                <button
                  key={stem}
                  className={cn(
                    "h-8 rounded-md px-3 text-sm font-medium capitalize transition",
                    selectedTrack === stem
                      ? "bg-[#20231f] text-white"
                      : "text-[#555d50] hover:bg-[#efede5]",
                  )}
                  onClick={() => switchTrack(stem)}
                  type="button"
                >
                  {stem}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-5 rounded-lg border border-[#d8d4c8] bg-white p-4">
            <div className="min-h-40 overflow-hidden rounded-lg border border-[#ebe8de] bg-[#fbfaf6]">
              <div ref={playlistContainerRef} className="session-playlist" />
              {!isWaveformReady && !waveformError && (
                <div className="flex h-40 items-center justify-center text-sm text-[#697164]">
                  Loading waveforms...
                </div>
              )}
              {waveformError && (
                <div className="flex h-40 items-center justify-center text-sm text-[#8a4f38]">
                  Waveform could not be loaded.
                </div>
              )}
            </div>

            <div className="mt-4 flex items-center gap-3">
              <button
                className="flex size-11 shrink-0 items-center justify-center rounded-lg bg-[#d7ff63] text-[#171714] shadow-sm transition hover:bg-[#c9f257]"
                disabled={!isWaveformReady}
                onClick={togglePlayback}
                type="button"
                aria-label={isPlaying ? "Pause" : "Play"}
              >
                {isPlaying ? (
                  <Pause className="size-5 fill-current" />
                ) : (
                  <Play className="size-5 fill-current" />
                )}
              </button>
              <div className="min-w-0 flex-1">
                <input
                  aria-label="Seek"
                  className="h-2 w-full accent-[#20231f]"
                  max={duration || 0}
                  min={0}
                  onChange={(event) => {
                    const nextTime = Number(event.target.value);
                    playlistEmitterRef.current?.emit(
                      "select",
                      nextTime,
                      nextTime,
                    );
                    setCurrentTime(nextTime);
                  }}
                  type="range"
                  value={currentTime}
                />
                <div className="mt-1 flex justify-between text-xs text-[#6b7365]">
                  <span>{formatTime(currentTime)}</span>
                  <span>{formatTime(duration)}</span>
                </div>
              </div>
              <Volume2 className="hidden size-5 shrink-0 text-[#6b7365] sm:block" />
            </div>
          </div>
        </div>

      </div>

      <TranscriptPanel path={song.transcriptPath} currentTime={currentTime} />
    </div>
  );
}

function TranscriptPanel({
  path,
  currentTime,
}: {
  path?: string;
  currentTime: number;
}) {
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [status, setStatus] = useState<"idle" | "loading" | "error">("idle");
  const activeSegmentRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!path) {
      setTranscript(null);
      setStatus("idle");
      return;
    }

    let isMounted = true;
    setStatus("loading");

    fetch(path)
      .then((response) => {
        if (!response.ok) throw new Error("Transcript unavailable");
        return response.json() as Promise<Transcript>;
      })
      .then((nextTranscript) => {
        if (!isMounted) return;
        setTranscript(nextTranscript);
        setStatus("idle");
      })
      .catch(() => {
        if (!isMounted) return;
        setTranscript(null);
        setStatus("error");
      });

    return () => {
      isMounted = false;
    };
  }, [path]);

  const activeSegmentIndex = transcript
    ? transcript.segments.findIndex(
        (seg) => currentTime >= seg.start && currentTime < seg.end,
      )
    : -1;

  useEffect(() => {
    activeSegmentRef.current?.scrollIntoView({
      block: "nearest",
      behavior: "smooth",
    });
  }, [activeSegmentIndex]);

  if (!path) {
    return (
      <p className="rounded-lg bg-[#f5f3eb] p-3 text-sm leading-5 text-[#697164]">
        No transcript available for this song.
      </p>
    );
  }

  return (
    <div className="rounded-lg border border-[#d8d4c8] bg-[#fbfaf6]">
      <div className="flex items-center gap-2 border-b border-[#ebe8de] px-4 py-3">
        <FileText className="size-4 text-[#596154]" />
        <p className="text-sm font-semibold">Transcript</p>
      </div>

      {status === "loading" && (
        <p className="px-4 py-4 text-sm text-[#697164]">Loading transcript...</p>
      )}

      {status === "error" && (
        <p className="px-4 py-4 text-sm text-[#8a4f38]">
          Transcript could not be loaded.
        </p>
      )}

      {transcript && (
        <div className="max-h-72 overflow-y-auto px-4 py-3 space-y-4">
          {transcript.segments.map((segment, segIndex) => {
            const isActiveSegment = segIndex === activeSegmentIndex;
            const words = segment.words ?? [];

            return (
              <div
                key={`${segment.start}-${segment.speaker}`}
                ref={isActiveSegment ? activeSegmentRef : null}
              >
                <p className="mb-1.5 text-xs text-[#8d9288]">
                  {segment.speaker.replace(/_/g, " ")}
                  <span className="ml-2">{formatTime(segment.start)}</span>
                </p>
                <p className="text-sm leading-7">
                  {words.length > 0
                    ? words.map((w, wIndex) => {
                        const isActiveWord =
                          currentTime >= w.start && currentTime < w.end;
                        return (
                          <span
                            key={`${w.start}-${wIndex}`}
                            className={cn(
                              "transition-colors duration-75",
                              isActiveWord
                                ? "rounded bg-[#d7ff63] px-0.5 font-semibold text-[#171714]"
                                : isActiveSegment
                                  ? "text-[#343a30]"
                                  : "text-[#8d9288]",
                            )}
                          >
                            {w.word}
                            {wIndex < words.length - 1 ? " " : ""}
                          </span>
                        );
                      })
                    : segment.text}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}


function formatTime(seconds: number) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";

  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = Math.floor(seconds % 60)
    .toString()
    .padStart(2, "0");

  return `${minutes}:${remainingSeconds}`;
}

function ProcessButton({ song, job, opts }: { song: Song; job?: JobStatus; opts?: SongOpts }) {
  const [pending, setPending] = useState(false);
  const [startError, setStartError] = useState("");

  const needsStems =
    !song.stems.includes("vocals") || !song.stems.includes("instrumental");
  const needsTranscript = !song.transcriptPath;
  const needsWork = needsStems || needsTranscript;

  if (!needsWork || job?.status === "done") return null;

  const isProcessing = job?.status === "processing" || pending;
  const label = needsStems ? "Separate + Transcribe" : "Transcribe";

  return (
    <div className="flex flex-col items-end gap-1">
      <button
        type="button"
        disabled={isProcessing}
        onClick={async (e) => {
          e.stopPropagation();
          setStartError("");
          setPending(true);
          try {
            const res = await fetch(`/api/process/${song.folder}`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                model: opts?.model,
                keepAllStems: opts?.stemMode === "all",
                transcribe: opts?.transcribe ?? true,
              }),
            });
            if (!res.ok) {
              const body = await res.json().catch(() => ({}));
              setStartError(body.error ?? `Error ${res.status}`);
            }
          } catch {
            setStartError("Network error");
          } finally {
            setPending(false);
          }
        }}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition",
          isProcessing
            ? "cursor-not-allowed bg-[#efede5] text-[#8d9288]"
            : "bg-[#20231f] text-white hover:bg-[#2f342e]",
        )}
      >
        {isProcessing ? (
          <Loader2 className="size-3 animate-spin" />
        ) : (
          <Wand2 className="size-3" />
        )}
        {job?.status === "processing" ? job.step : pending ? "Starting…" : label}
      </button>
      {startError && (
        <p className="text-xs text-[#8a4f38]">{startError}</p>
      )}
    </div>
  );
}
