"""Local first-run setup. Downloads only pinned tools; game data stays local."""
from __future__ import annotations
from pathlib import Path, PureWindowsPath
import argparse, ctypes, fnmatch, hashlib, json, os, platform, re, shutil, struct, subprocess, sys, threading, time
import urllib.request, urllib.error, zipfile

ROOT=Path(__file__).resolve().parents[1]
STATE=ROOT/'.setup'
BUILD=ROOT/'build-release'
WINDOWS=os.name=='nt'
EXE=BUILD/('Tekken_3_Expanded.exe' if WINDOWS else 'Tekken_3_Expanded')
# A new value makes existing installs generate and rebuild once (generated
# code, setup). A change of the TTT1 import's output does not need it: that is
# tools/ttt1_import_version.py's TTT1_IMPORT_VERSION.
RELEASE='0.1.4-easy-setup'

def content_registry():
    """tools/content_registry.py: the content the setup makes and the build
    stages (tools/content_registry.json), one entry each."""
    if 'content_registry' not in sys.modules:
        import importlib.util
        spec=importlib.util.spec_from_file_location('content_registry',Path(__file__).resolve().parents[1]/'tools/content_registry.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        sys.modules['content_registry']=module
    return sys.modules['content_registry']
CONTENT=content_registry()

def content_made(key):
    """The folder the setup writes the content into (CMakeLists.txt stages it from there)."""
    return ROOT/CONTENT.entry(key)['made']

def content_installed(key):
    """Its copy beside the game."""
    return BUILD/CONTENT.entry(key)['installed']

class _Lock(dict):
    """launcher/tools.lock.json, the pinned downloads: Windows only (the compiler
    pack), read when first needed, so macOS and Linux never need it."""
    def __missing__(self,key):
        if not self:
            path=ROOT/'launcher/tools.lock.json'
            try:self.update(json.loads(path.read_text(encoding='utf-8')))
            except (OSError,ValueError) as error:
                raise SetupError(f'{path.name} is missing or damaged: get this folder again (git pull, or the whole ZIP).') from error
        return dict.__getitem__(self,key)
LOCK=_Lock()

class SetupError(Exception):
    pass

class WrongInput(SetupError):
    """A file the player gave that the setup cannot use. input: its command-line
    option without the dashes (launcher/headless.py: disc, ttt-rom, t3-rom,
    ttt-ps2, dr-psp), which the command line names in its wrong-input line."""
    def __init__(self,input,message):
        super().__init__(message);self.input=input

# The command line (launcher/headless.py) sets these: no question is ever asked
# (an optional file the setup cannot use is a WrongInput), the Windows build
# tools are downloaded only with --allow-downloads, the add-ons of --skip-addon
# are left out, the applications menu entry is not written. REPORT(event, data)
# takes the progress in place of the JSON events or the terminal's lines.
HEADLESS=False
ALLOW_DOWNLOADS=True
SKIP_ADDONS=()
REPORT=None
# Written once a setup has finished, gone while one runs: what it was given (the
# command line's "Already built"), and the file launchers wait for.
COMPLETE='complete.json'

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

TEXT=False    # --text: plain lines for a terminal instead of the launcher's JSON events

# Two parts of the setup at the same time (beside): each on its own thread, the
# lines of both in one log. LANE.name: the part this thread runs (None: the setup
# does one thing at a time), LANE.side: its Side when another part can stop it.
LANE=threading.local()
LOG_LOCK=threading.RLock()    # one line at a time, in the log and on the output
BOARD=None                    # what the two parts are at, while they run (Board)

class Board:
    """What the setup window says while two parts run: the first one's message and
    detail, and under it what the other is at. names: the parts, the one shown
    first (the longest) first; once it is done the other is shown alone."""
    def __init__(self,names):
        self.said={name:{} for name in names}
    def tell(self,name,data):
        """The part's news; returns (the event's words, whether they are the second part's)."""
        mine=self.said.setdefault(name,{})
        if data.get('message'):mine.clear();mine['message']=data['message'];mine['detail']=data.get('detail','')
        elif data.get('detail'):mine['detail']=mine['counter']=data['detail']
        return self.words(),name!=next(iter(self.said),name)
    def done(self,name):self.said.pop(name,None)
    def words(self):
        parts=[s for s in self.said.values() if s]
        if not parts:return {}
        beside=[s['message']+(f" ({s['counter']})" if s.get('counter') else '') for s in parts[1:]]
        return {'message':parts[0]['message'],
                'detail':'\n'.join([x for x in (parts[0]['detail'],) if x]+[f'At the same time: {x}.' for x in beside])}

def emit(event='status', **data):
    with LOG_LOCK:return emit_now(event,**data)

def emit_now(event='status', **data):
    # In the log: every step the player is shown (not the progress counters, detail alone), and how it ends.
    said=' - '.join(x for x in (data.get('message'),data.get('detail')) if x)
    if said and (data.get('message') or event!='status'):
        log_line({'error':'ERROR: ','complete':'Done: ','apk':'APK: '}.get(event,'== ')+said)
    lane=getattr(LANE,'name',None)
    words,second=BOARD.tell(lane,data) if BOARD and lane and event=='status' else (None,False)
    if REPORT:REPORT(event,{**data,'beside':True} if second else data);return
    if TEXT:
        line='  '.join(x for x in (data.get('message'),data.get('detail')) if x)
        if line:print(('Error: ' if event=='error' else '')+line,flush=True)
        return
    if words:data=words
    print(json.dumps({'event':event,**data}),flush=True)

def save_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    temp.replace(path)

def load_json(path):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}

def ready():
    state=load_json(STATE/'ready.json')
    if state.get('release')!=RELEASE or not EXE.is_file():return False
    if not (ROOT/'disc/Tekken 3 (USA).cue').is_file():return False
    try:
        if digest(EXE)!=state.get('exe_sha256'):return False
        # A content older than this checkout (after a git pull or a new release: the
        # module tools/content_registry.json names for its version), or never made
        # for an install set up before it existed (content_wanted).
        inputs=load_json(STATE/'last-inputs.json')
        for content in CONTENT.with_state():
            key=content['key']
            if content_wanted(key,state,inputs) and not content_current(key,content_installed(key)):return False
        # An add-on added, removed or updated since the build.
        if addons_signature()!=state.get('addons',[]):return False
        # A source the last build read has changed since (a fix unpacked over the same release, B190).
        if sources_changed():return False
    except OSError:return False
    return True

def content_current(key,folder):
    """The folder holds this version of the content (tools/content_registry.py
    current); the TTT1 catalogue also needs each guest's combat pack."""
    if key=='ttt1':return ttt1_current(folder)
    return CONTENT.current(key,folder)

def content_wanted(key,state,inputs):
    """ready.json says the setup made the content; an install set up before
    ready.json recorded it wants what it was given then (inputs: its
    last-inputs.json): the arcade stages with tekken3.zip, TTT's stages and
    music with the TTT1 characters (jun: their name before 1.0), the PS2 music
    and effects with the TTT PS2 disc too."""
    before=bool(state.get('ttt1',state.get('jun')))
    disc=before and bool(inputs.get('ttt_disc'))
    earlier={'ttt1':state.get('jun'),'arcade-stages':bool(inputs.get('tekken3')),'ttt-stages':before,'ttt-music':before,
             'ttt-ps2-music':disc,'ps2-effects':disc}
    return state.get(CONTENT.entry(key)['state'],earlier.get(key))

def content_ready(key,pc=True):
    """This version of the content is here: the player's file is not read again
    for it. Only beside the game (workspace/ freed): the build keeps that copy."""
    made=content_made(key)
    if content_current(key,made):return True
    return pc and not (made/CONTENT.entry(key)['version']['stamp']).exists() and content_current(key,content_installed(key))

def import_version():
    """tools/ttt1_import_version.py: TTT1_IMPORT_VERSION, the stamp, the update steps."""
    return CONTENT.version_module('ttt1')

def ttt1_current(folder):
    V=import_version()
    return ttt1_ready(folder) and V.read_stamp(folder)>=V.TTT1_IMPORT_VERSION

def android_ready():
    """A game prepared for Android alone (prepare(..., pc=False)): its generated
    code, disc and current imports are here, without the PC build."""
    state=load_json(STATE/'android.json')
    # Each content the build stages from workspace/ (the cinematics have their own folder there).
    for content in CONTENT.with_state():
        key=content['key']
        if content.get('made') and state.get(content['state']) and not content_current(key,content_made(key)):return False
    return (state.get('release')==RELEASE and (ROOT/'generated/SLUS_004.02_dispatch.c').is_file()
            and (ROOT/'disc/Tekken 3 (USA).cue').is_file())

def ttt1_ready(folder):
    """A TTT1 characters catalogue (tools/ttt1_stage_roster.py) with every
    listed character's combat pack."""
    listed=folder/'guests.txt'
    # One guest a line: its key, then its moveset and arena columns.
    keys=[l.split()[0] for l in listed.read_text(encoding='utf-8').splitlines() if l.split()] if listed.is_file() else []
    return bool(keys) and all((folder/f'{k.capitalize()}-TTT1-combat.jmv').is_file() for k in keys)

# The TTT1 import's catalogue, and its copy beside the game, which stays when
# "free up disk space" deletes workspace/.
WORK=ROOT/'workspace/ttt1-import'
ROSTER=content_made('ttt1')
INSTALLED=content_installed('ttt1')
# TTT Cinematics (tools/ttt_cinematics.py), beside the catalogue.
CINEMATICS=content_installed('ttt-cinematics')
# The same for the Android game set up alone (Build Android APK): the APK
# takes it as mods/ttt-cinematics (tools/android/make_apk.py).
ANDROID_CINEMATICS=ROOT/CONTENT.entry('ttt-cinematics')['android']

# Arcade Stages (tools/arcade_stages/install.py): the stage packs made from
# tekken3.zip, which CMakeLists.txt stages beside the game (PC and Android),
# and their copy there, which stays when "free up disk space" deletes workspace/.
ARCADE_STAGES_PACKS=content_made('arcade-stages')
ARCADE_STAGES_INSTALLED=content_installed('arcade-stages')

def arcade_stages_version():
    """tools/arcade_stages/version.py: ARCADE_STAGES_VERSION and the stamp."""
    return CONTENT.version_module('arcade-stages')

def arcade_stages_made(pc=True):
    """This version's arcade stage packs are here: tekken3.zip is not read for them."""
    return content_ready('arcade-stages',pc)

def prepare_arcade_stages(tekken3,env,pc=True):
    """The 13 arcade stage packs from tekken3.zip, with the arcade's 2D art
    (the stock fighters' selector portraits, B186; the HUD lettering, round
    timer and round marks, F41), unless this version is already there.
    Optional: a failure keeps what an earlier setup made, else the PS1
    stages (stages_kept). True when the packs are ready."""
    if arcade_stages_made(pc):return True
    emit(message='Preparing the arcade stages',detail='Converting the Tekken 3 arcade stages and 2D art from your tekken3.zip.')
    try:
        run([sys.executable,ROOT/'tools/arcade_stages/install.py','--tekken3',tekken3,'--out',ARCADE_STAGES_PACKS],environment=env,
            friendly='The arcade stages could not be prepared.')
    except SetupError:
        kept=stages_kept(pc)
        emit(message='Skipping the arcade stages',detail='They could not be prepared from your tekken3.zip (see the setup log): '+kept+'.')
        return False
    return True

# TTT Stages (TTT Stages S7): TTT's 15 stage packs (tools/arcade_stages/install.py
# --ttt1) and their music (tools/ttt_stages/music_install.py), made from
# tektagt.zip with the TTT1 characters, staged by CMakeLists.txt beside the game
# (PC and Android) as mods/ttt-stages and mods/ttt-music; their copies there stay
# when "free up disk space" deletes workspace/.
TTT_STAGES_PACKS=content_made('ttt-stages')
TTT_STAGES_INSTALLED=content_installed('ttt-stages')
TTT_MUSIC_PACK=content_made('ttt-music')
TTT_MUSIC_INSTALLED=content_installed('ttt-music')
# Their PS2 version (tools/ttt_stages/ps2_music_install.py), copied from the
# player's TTT PS2 disc when one is given: mods/ttt-ps2-music.
TTT_PS2_MUSIC_PACK=content_made('ttt-ps2-music')
TTT_PS2_MUSIC_INSTALLED=content_installed('ttt-ps2-music')
# Devil's and Angel's PS2 laser textures (tools/ps2/ttt_laser_install.py),
# read on the same disc: mods/ttt-ps2-laser.
TTT_PS2_LASER_PACK=content_made('ps2-effects')
TTT_PS2_LASER_INSTALLED=content_installed('ps2-effects')

def laser_version():
    """tools/ps2/laser_version.py: LASER_VERSION and the stamp."""
    return CONTENT.version_module('ps2-effects')

def ttt_music_version():
    """tools/ttt_stages/music_version.py: MUSIC_VERSION and the stamp."""
    return CONTENT.version_module('ttt-music')

def ttt_ps2_music_made(pc=True):
    """This version's PS2 music of the TTT stages is here: the disc is not read for it."""
    return content_ready('ttt-ps2-music',pc)

def prepare_ttt_ps2_music(ttt_disc,env,pc=True,keep=False):
    """The TTT stages' PS2 music (GAME OPTION's BGM SELECT: REMIXED), copied
    from the TTT PS2 disc unless this version is already there. Optional:
    without the disc, an earlier copy goes and the stages keep their arcade
    music; a failure only does the same. keep: the disc was given but set
    aside as unusable this time (B85), a current copy stays. Ready or not."""
    if not ttt_disc:
        if keep:return ttt_ps2_music_made(pc)
        for folder in (TTT_PS2_MUSIC_PACK,*([TTT_PS2_MUSIC_INSTALLED] if pc else [])):remove_tree(folder,best_effort=True)
        return False
    if ttt_ps2_music_made(pc):return True
    if not Path(ttt_disc).is_file():
        log_line(f"{ttt_disc}: missing, the TTT stages' PS2 music skipped")
        emit(message="Skipping the TTT stages' PS2 music",detail='Your Tekken Tag Tournament PS2 disc is no longer where the setup found it. Choose it again to add it.')
        return False
    emit(message="Preparing the TTT stages' PS2 music",detail='Copying the music of the Tekken Tag Tournament stages from your PS2 disc.')
    try:run([sys.executable,ROOT/'tools/ttt_stages/ps2_music_install.py','--ttt-disc',ttt_disc,'--out',TTT_PS2_MUSIC_PACK],
            environment=env,friendly="The TTT stages' PS2 music could not be prepared.")
    except SetupError:
        emit(message="Skipping the TTT stages' PS2 music",detail='It could not be copied from your PS2 disc (see the setup log). The TTT stages keep their arcade music.')
        return False
    return True

def ttt_ps2_laser_made(pc=True):
    """This version's PS2 laser textures are here: the disc is not read for them."""
    return content_ready('ps2-effects',pc)

def prepare_ttt_ps2_laser(ttt_disc,env,pc=True,keep=False):
    """The TTT PS2 effects: Devil's and Angel's laser textures, the
    fighters' strong-hit effects (tools/ps2/laser_version.py HITSPARK_FILES) and Unknown's katana and dagger, read on
    the TTT PS2 disc and converted (tools/ps2/ttt_laser_install.py) unless
    this version is already there. Optional, as the PS2 music: without the
    disc an earlier copy goes; a failure, or another version of the disc,
    only keeps the arcade's yellow beam, TTT1's hit effects and Unknown's
    energy blade. keep: as for the PS2 music. Ready or not."""
    if not ttt_disc:
        if keep:return ttt_ps2_laser_made(pc)
        for folder in (TTT_PS2_LASER_PACK,*([TTT_PS2_LASER_INSTALLED] if pc else [])):remove_tree(folder,best_effort=True)
        return False
    if ttt_ps2_laser_made(pc):return True
    if not Path(ttt_disc).is_file():
        log_line(f"{ttt_disc}: missing, the TTT PS2 effects (Devil's and Angel's laser, the fighters' hit effects, Unknown's weapons) skipped")
        emit(message="Skipping the TTT PS2 effects",detail='Your Tekken Tag Tournament PS2 disc is no longer where the setup found it. Choose it again to add it.')
        return False
    emit(message="Preparing the TTT PS2 effects",detail="Reading Devil's and Angel's laser, the fighters' strong-hit effects, and Unknown's katana and dagger on your PS2 disc.")
    try:run([sys.executable,ROOT/'tools/ps2/ttt_laser_install.py','--ttt-disc',ttt_disc,'--out',TTT_PS2_LASER_PACK],
            environment=env,friendly="The TTT PS2 effects could not be prepared.")
    except SetupError:
        emit(message="Skipping the TTT PS2 effects",detail="They could not be read on your PS2 disc (see the setup log). Devil's and Angel's lasers keep the arcade's yellow beam, the fighters their TTT1 hit effects, Unknown her energy blade.")
        return False
    return True

def prepare_ttt_stages(ttt,env,pc=True):
    """TTT's stage packs and their music from tektagt.zip, each unless this
    version is already there. Optional: a failure, or tektagt.zip no longer
    where it was, only keeps Tekken 3's stages and music (the STAGES row stays
    hidden without the packs). (stages ready, music ready)."""
    made=[]
    for what,key,command in (
            ('stages','ttt-stages',[ROOT/'tools/arcade_stages/install.py','--ttt1',ttt,'--out',TTT_STAGES_PACKS]),
            ('music','ttt-music',[ROOT/'tools/ttt_stages/music_install.py','--ttt1',ttt,'--out',TTT_MUSIC_PACK])):
        if content_ready(key,pc):
            made.append(True);continue
        name='the TTT stages' if what=='stages' else "the TTT stages' music"
        if not Path(ttt).is_file():
            log_line(f'{ttt}: missing, {name} skipped')
            emit(message=f'Skipping {name}',detail='Your tektagt.zip is no longer where the setup found it. Choose it again to add them.')
            made.append(False);continue
        emit(message=f'Preparing {name}',detail=('Converting the Tekken Tag Tournament arcade stages' if what=='stages'
             else 'Preparing the music of the Tekken Tag Tournament arcade stages')+' from your tektagt.zip.')
        try:run([sys.executable,*command],environment=env,friendly=f'{name[0].upper()+name[1:]} could not be prepared.')
        except SetupError:
            emit(message=f'Skipping {name}',detail="They could not be prepared from your tektagt.zip (see the setup log). The game keeps Tekken 3's stages and music.")
            made.append(False)
        else:made.append(True)
    return tuple(made)

def cinematics_off(folder):
    """The option turned off: the feature finds no trigger table and plays
    nothing (cinematics.txt: the old way's settings, before 1.3.0)."""
    for name in ('triggers.txt','cinematics.txt'):
        try:(folder/name).unlink()
        except FileNotFoundError:pass

def cinematics_models_ready():
    """Jin's models for the TTT cinematics, made once from the import's work files."""
    return all((CINEMATICS/f'{m}-TTT1-arcade-P1.{e}').is_file() for m in ('JinPlain','DevilJinEnd') for e in ('3dm','relocs','tim'))

# The Dark Resurrection movesets (tools/dr_setup.py): a native's DR moves, a third choice on
# its MOVESET card, read from the player's PSP disc. Optional, with the TTT1 characters
# (a DR pack starts from the native's TTT1 pack): written into the catalogue after the TTT1
# import, then copied beside the game with it.
DR_EXPECTED='Expected: Tekken: Dark Resurrection USA for PSP (ULUS-10139), as an .iso.'

def dr_tools():
    """tools/dr_import_version.py and tools/dr_setup.py (this checkout's, as import_version)."""
    tools=str(Path(__file__).resolve().parents[1]/'tools')
    if tools not in sys.path:sys.path.insert(0,tools)
    import dr_import_version,dr_setup
    return dr_import_version,dr_setup

def names_and(names):
    return ', '.join(names[:-1])+' and '+names[-1] if len(names)>1 else ''.join(names)

def dr_words():
    """What the DR import makes, for the player: (the natives given a DR moveset, the DR
    characters), by name, from this checkout's tools/dr_import_version.py."""
    V=dr_tools()[0];import dr_catalog
    return [k.capitalize() for k in V.NATIVES],[dr_catalog.NAMES.get(k,k) for k in V.CHARACTERS]

def dr_converting():
    natives,characters=dr_words()
    made=([f"{natives[0]}'s moves" if len(natives)==1 else f'the moves of {names_and(natives)}'] if natives else [])+\
         ([f'making {names_and(characters)}'] if characters else [])
    return f"Converting {' and '.join(made) or 'nothing'} from your Tekken: Dark Resurrection PSP disc. This takes 2 to 5 minutes."

def dr_without():
    """What the player has without the DR import: the natives on their own moves, no DR page
    (a page only when this version makes DR characters: none in 1.5.0, F34)."""
    V=dr_tools()[0]
    natives=V.NATIVES and dr_words()[0]
    page=' and the selector has no DARK RESURRECTION page' if V.CHARACTERS else ''
    if not natives:return 'The selector has no DARK RESURRECTION page.' if V.CHARACTERS else 'nothing changes.'
    one=len(natives)==1
    return (f"{names_and(natives)} {'keeps his' if one else 'keep their'} Tekken 3 and TTT1 moves (no TEKKEN 5 DR on "
            f"{'his' if one else 'their'} MOVESET card){page}.")

def dr_missing(folder):
    """What this checkout's DR import makes and the folder lacks (tools/dr_catalog.py missing)."""
    dr_tools();import dr_catalog
    return dr_catalog.missing(folder)

def dr_current(folder):
    return content_current('dr-content',folder)

def dr_made():
    """This version's DR movesets are in the catalogue (or, workspace/ freed, beside the game)."""
    return dr_current(ROSTER) or (not ttt1_ready(ROSTER) and dr_current(INSTALLED))

def dr_off(folder):
    """Tekken 5 DR Content unticked: the DR import taken out of a catalogue (its <Name>-DR-*
    files, natives.txt's "dr" lines, dr-characters.txt, the stamp and dr_pack's report), as if
    never made."""
    folder=Path(folder)
    if not folder.is_dir():return
    V=dr_tools()[0]
    gone=sorted(folder.glob('*-DR-*'))
    for p in gone:p.unlink()
    natives=folder/'natives.txt'
    if natives.is_file():
        lines=natives.read_text().splitlines()
        kept=[l for l in lines if not (len(l.split())==4 and l.split()[3]=='dr')]
        if kept!=lines:natives.write_text(''.join(l+'\n' for l in kept))
    # report.json: tools/psp/dr_pack.py's report, written beside its pack (nothing else writes one there).
    for name in (V.CATALOG,V.STAMP,'report.json'):(folder/name).unlink(missing_ok=True)
    if gone:log_line(f'Tekken 5 DR Content off: {len(gone)} DR files removed from {folder}')

def dr_zip_names(include_ttt1=True,reimport=False):
    """B203: the DR characters whose model this setup's DR import builds from tektagt.zip as well
    (tools/dr_setup.py ttt1_zip_needed: the DR model chain's TTT1 study is not made yet, as after
    "free up disk space"), by name. None with a new TTT1 import: it checks the zip itself."""
    if not include_ttt1 or reimport:return []
    _,S=dr_tools();import dr_catalog
    return [dr_catalog.NAMES.get(k,k) for k in S.ttt1_zip_needed(ROSTER)]

def dr_zip_noted():
    """The tektagt.zip the DR model chain finds by itself (the TTT1 import's source.json, else
    TTT1_ZIP) when it is still there, else None."""
    dr_tools()
    try:
        import dr_model_install
        return dr_model_install.ttt1_zip(ROSTER)
    except (ImportError,SystemExit):return None

def dr_roster():
    """workspace/ was deleted: the DR import goes into a copy of the catalogue beside the game, as update_ttt1's steps do."""
    if not ttt1_ready(ROSTER) and ttt1_ready(INSTALLED):
        remove_tree(ROSTER);shutil.copytree(INSTALLED,ROSTER)

def dr_to_make(dr_iso,keep=False,anew=False):
    """prepare_dr would run the DR import. anew: the catalogue is being imported again, without its DR files."""
    return bool(dr_iso) and not keep and Path(dr_iso).is_file() and (anew or not dr_current(ROSTER) or bool(dr_missing(ROSTER)))

def dr_ttt1_given(ttt1):
    """tools/dr_setup.py's option for the tektagt.zip the setup was given (B203); none without it: the one the
    TTT1 import noted."""
    return ['--ttt1',ttt1] if ttt1 and ttt1_zip_problem(ttt1) is None else []

def prepare_dr_models(dr_iso,env,ttt1=None):
    """The TTT1 study the DR models start from (tools/dr_setup.py's part "models", about a minute), made while the
    TTT1 characters are imported: it reads tektagt.zip and the DR disc only. A head start: the DR import makes what
    is missing of it, and says why when it cannot."""
    if not dr_tools()[1].ttt1_zip_needed(ROSTER):return
    emit(message='Preparing the Dark Resurrection models',detail="Measuring the TTT1 models they are built on.")
    try:run([sys.executable,ROOT/'tools/dr_setup.py','--iso',dr_iso,'--roster',ROSTER,*dr_ttt1_given(ttt1),'--part','models:'],
            environment=env,friendly='The study of the TTT1 models stopped.')
    except SetupError as error:log_line(f'{error} The Dark Resurrection import will make it.')

def prepare_dr(dr_iso,env,keep=False,ttt1=None):
    """The DR movesets in the catalogue, unless this version is already there.
    Optional: without the disc an earlier version stays; a failure or a missing
    disc leaves the natives on their Tekken 3 and TTT1 moves. ttt1: the
    tektagt.zip the setup was given, read by the DR models (dr_zip_names).
    Ready or not."""
    if not dr_iso or keep:return dr_made()
    # A partial import (a DR character or moveset left out) is tried again with the disc.
    if dr_current(ROSTER) and not dr_missing(ROSTER):return True
    if not Path(dr_iso).is_file():
        log_line(f'{dr_iso}: missing, the Dark Resurrection movesets skipped')
        emit(message='Skipping the Dark Resurrection movesets',detail='Your Dark Resurrection PSP disc is no longer where the setup found it. Choose it again to add them.')
        return False
    dr_roster()
    emit(message='Adding the Dark Resurrection movesets',detail=dr_converting())
    log=STATE/'setup.log';start=log.stat().st_size if log.is_file() else 0
    # The zip is read by the chain only when its TTT1 study is not made.
    try:run([sys.executable,ROOT/'tools/dr_setup.py','--iso',dr_iso,'--roster',ROSTER,*dr_ttt1_given(ttt1)],environment=env,
            friendly='The Dark Resurrection movesets could not be prepared.',progress='Dark Resurrection')
    except SetupError:
        emit(message='Skipping the Dark Resurrection movesets',detail='They could not be prepared from your PSP disc (see the setup log). '+dr_without())
        return False
    dr_partial(ROSTER,dr_causes(log,start))
    return True

def dr_causes(log,start=0):
    """{DR character key: why it was left out} from dr_setup.py's lines in the setup log after `start`:
    'tektagt.zip', 'model' or 'pack' (tools/dr_setup.py cause)."""
    try:
        with log.open('rb') as f:f.seek(start);text=f.read().decode('utf-8','replace')
    except OSError:return {}
    return dict(re.findall(r'^'+LOG_STAMP+r'(\w+) left out \[([\w.]+)\]',text,re.M))

def dr_partial(folder,causes=None):
    """Said, like an optional file set aside (B85), when the import left something out, with its
    cause (B203: a DR model left out for want of tektagt.zip was blamed on the PSP disc)."""
    gone=dr_missing(folder)
    if not gone:return
    dr_tools();import dr_catalog
    why={dr_catalog.NAMES.get(k,k):c for k,c in (causes or {}).items()}
    no_zip=[n for n in gone if why.get(n)=='tektagt.zip']
    model=[n for n in gone if why.get(n)=='model']
    disc=[n for n in gone if n not in no_zip and n not in model]
    said=[]
    if disc:said.append(f"Your PSP disc did not give {', '.join(disc)} (see the setup log).")
    if model:said.append(f"The model of {names_and(model)} could not be built from your PSP disc and your tektagt.zip (see the setup log).")
    if no_zip:said.append(f"{names_and(no_zip)} {'needs' if len(no_zip)==1 else 'need'} your tektagt.zip as well: a Dark Resurrection "
                          "character's model is built from it and from your PSP disc, and the setup could not find it. "
                          "Choose your tektagt.zip in the setup, then run it again.")
    log_line(f"Dark Resurrection import partial, missing: {', '.join(gone)}"
             +''.join(f' ({n}: {why[n]})' for n in gone if n in why))
    emit(message='Going on without part of Dark Resurrection',detail=' '.join(said)+' The rest of Dark Resurrection is in the game.')

def ttt1_plan(tekken3=None,cinematics=False):
    """What brings the TTT1 characters to this import version: ('current',[])
    nothing; ('update',steps) those update steps (tools/ttt1_import_version.py),
    on the roster or, workspace/ deleted, on a copy of build-release/mods/ttt1;
    ('import',[]) a new import from the ROM."""
    V=import_version()
    folder=ROSTER if ttt1_ready(ROSTER) else INSTALLED if ttt1_ready(INSTALLED) else None
    if folder is None:return 'import',[]
    # Options the earlier setup was run without.
    if tekken3 and not any(p.is_file() for p in (ROOT/'workspace/difficulty/levels.bin',BUILD/'mods/difficulty/levels.bin')):
        return 'import',[]
    # The TTT cinematics need Jin's models, made from the work files.
    if cinematics and not cinematics_models_ready() and not ((WORK/'ttt1/bankedroms.bin').is_file() and (WORK/'captures').is_dir()):
        return 'import',[]
    steps=V.update_steps(V.read_stamp(folder))
    if steps is None:return 'import',[]
    work=(WORK/'ttt1/bankedroms.bin').is_file() and (WORK/'captures').is_dir() and folder==ROSTER
    if not work and any(V.STEPS[s][0]=='workspace' for s in steps):return 'import',[]
    return ('update' if steps else 'current'),steps

def update_ttt1(steps,env):
    """tools/ttt1_setup.py --update: the update steps, no MAME, each in the log."""
    V=import_version()
    if not ttt1_ready(ROSTER):
        # workspace/ was deleted: work on a copy of the installed catalogue.
        log_line(f'TTT1 update: {ROSTER} missing, working on a copy of {INSTALLED}')
        remove_tree(ROSTER);shutil.copytree(INSTALLED,ROSTER)
    log_line('TTT1 update steps: '+', '.join(f'{s} ({V.STEPS[s][1]})' for s in steps))
    emit(message='Updating the TTT1 characters',detail=', '.join(V.STEPS[s][1] for s in steps)+'. No new import needed.')
    run([sys.executable,ROOT/'tools/ttt1_setup.py','--update','--roster',ROSTER],environment=env,
        friendly="The TTT1 characters' update could not finish. Open the setup log for details, then click Try again.")

def install_roster():
    """The roster beside the game, replacing the older copy (the build leaves
    it to this: TEKKEN3_CONTENT_SKIP in build_game)."""
    if not ttt1_ready(ROSTER):return
    temp=INSTALLED.with_name('ttt1.new')
    try:
        remove_tree(temp);shutil.copytree(ROSTER,temp)
        remove_tree(INSTALLED);temp.replace(INSTALLED)
    except OSError as error:
        log_line(str(error));raise SetupError('The TTT1 characters could not be copied beside the game. Close the game, then click Try again.') from error

# .setup/setup.log: one setup's log, the one before kept as setup.log.1. Each line starts with the
# time of day (the window and the backend both write to it), the player's home folder written ~.
# While two parts of the setup run (beside), each line also names its own: [21:50:26] [game] ...
LOG_STAMP=r'(?:\[\d\d:\d\d:\d\d\] )?(?:\[[\w ]+\] )?'   # for the regular expressions that read the log back
_home=None

def private(text):
    """text with the player's home folder written ~: a setup log pasted in a public issue names no one."""
    global _home
    if _home is None:
        home=str(Path.home()).rstrip('\\/')
        parts=[re.escape(x) for x in re.split(r'[\\/]',home)]
        _home=re.compile(r'[\\/]'.join(parts)+r'(?![^\\/\s\'"])',re.I if WINDOWS else 0) if len(home)>3 else False
    return _home.sub('~',text) if _home else text

def log_text(text):
    """The log's lines for text: the time of day before each one, and the part of the setup it is about when two run."""
    lane=getattr(LANE,'name',None)
    stamp=time.strftime('[%H:%M:%S] ')+(f'[{lane}] ' if lane else '')
    return ''.join(stamp+line+'\n' for line in private(str(text).rstrip('\n')).split('\n'))

def log_line(text):
    STATE.mkdir(exist_ok=True)
    with LOG_LOCK,(STATE/'setup.log').open('a',encoding='utf-8') as f:f.write(log_text(text))

_logs_started=set()

def start_log(title):
    """A setup's log, once per run: the last one kept as setup.log.1, then what this setup runs on
    (a second start in the same run, an update before an APK, only adds its title)."""
    STATE.mkdir(exist_ok=True);log=STATE/'setup.log'
    if log in _logs_started:log_line('--- '+title);return
    _logs_started.add(log)
    try:
        if log.is_file():os.replace(log,STATE/'setup.log.1')
    except OSError:pass   # open elsewhere: written over
    with log.open('w',encoding='utf-8') as f:f.write(title+'\n')
    import datetime
    log_line('Started '+datetime.datetime.now().astimezone().isoformat(sep=' ',timespec='seconds'))
    log_line(f'System: {platform.platform()}; Python {platform.python_version()} ({struct.calcsize("P")*8}-bit)')
    try:free=f'{shutil.disk_usage(ROOT).free/1e9:.1f} GB free'
    except OSError:free='free space unknown'
    log_line(f'Folder: {ROOT} ({free})')
    log_line('Options: '+(subprocess.list2cmdline(sys.argv[1:]) or 'none'))

def duration(seconds):
    """4 min 31 s, 12.3 s."""
    return f'{int(seconds//60)} min {int(seconds%60)} s' if seconds>=60 else f'{seconds:.1f} s'

def remove_tree(path,best_effort=False):
    """tools/remove_tree.py: a folder deleted even when File Explorer marked it
    read-only or system for its desktop.ini (B191, GH#249). Strict by default:
    a folder left half full raises. best_effort: what remains (a file held
    open) is logged and left there. True: the folder is gone."""
    tools=str(Path(__file__).resolve().parents[1]/'tools')
    if tools not in sys.path:sys.path.insert(0,tools)
    from remove_tree import remove_tree as remove
    if remove(path,best_effort=best_effort):return True
    log_line(f'{path}: could not be deleted completely, left as it is');return False

# Windows owns a process tree through a job: the setup window's Cancel (easy_launcher.py)
# closes the backend's, stop_tree() a command's.
class ProcessJob:
    def __init__(self):
        self.handle=None
        if os.name!='nt':return
        from ctypes import wintypes as w
        class Basic(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',w.DWORD),
                      ('min_work',ctypes.c_size_t),('max_work',ctypes.c_size_t),('count',w.DWORD),
                      ('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
        class Io(ctypes.Structure):
            _fields_=[(name,ctypes.c_uint64) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',Io),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),
                      ('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.CreateJobObjectW.argtypes=[ctypes.c_void_p,w.LPCWSTR];k.CreateJobObjectW.restype=w.HANDLE
        k.SetInformationJobObject.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD]
        k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
        k.CloseHandle.argtypes=[w.HANDLE]
        self.kernel=k;self.limits=Extended();self.handle=k.CreateJobObjectW(None,None)
        if not self.handle or not self.owns(True):
            self.close();raise OSError('Could not create the setup process group.')
    def owns(self,on):
        """Whether closing the job stops what runs in it."""
        self.limits.basic.flags=0x2000 if on else 0
        return self.kernel.SetInformationJobObject(self.handle,9,ctypes.byref(self.limits),ctypes.sizeof(self.limits))
    def assign(self,process):
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle,int(process._handle)):
            raise OSError('Could not manage the setup process group.')
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None
    def release(self):
        """Closed without stopping anything."""
        if self.handle:self.owns(False)
        self.close()

class Tree:
    """A command of the setup and every process it starts, stopped together: Windows, a job; elsewhere, its
    descendants as ps lists them (they stay in the backend's process group, which Cancel signals whole)."""
    def __init__(self,process):
        self.process=process;self.job=None
        if WINDOWS:
            try:self.job=ProcessJob();self.job.assign(process)
            except OSError:   # it has ended already
                if self.job:self.job.close();self.job=None
    def stop(self):
        if self.process.poll() is not None and not self.job:return
        if self.job:self.job.close();self.job=None
        elif not WINDOWS:
            held=set()   # held one by one before any is killed: none starts another meanwhile
            while new:={self.process.pid,*self.descendants()}-held:
                held|=new
                for pid in new:self.signal(pid,'SIGSTOP')
            for pid in held:self.signal(pid,'SIGKILL')
        try:self.process.kill()
        except OSError:pass
    @staticmethod
    def signal(pid,name):
        import signal
        try:os.kill(pid,getattr(signal,name))
        except OSError:pass
    def descendants(self):
        try:listed=subprocess.run(['ps','-A','-o','pid=,ppid=,stat='],capture_output=True,text=True).stdout
        except OSError:return []
        children={}
        for row in (l.split() for l in listed.splitlines()):
            if len(row)>2 and not row[2].startswith('Z'):children.setdefault(int(row[1]),[]).append(int(row[0]))
        found,look=[],[self.process.pid]
        while look:
            for pid in children.get(look.pop(),()):found.append(pid);look.append(pid)
        return found
    def ended(self):
        if self.job:self.job.release();self.job=None

class Stopped(BaseException):
    """This part of the setup is stopped because the other one failed or the player cancelled. Not an
    Exception: an optional step must not take it for its own failure and go on without."""

class Side:
    """A part of the setup on a thread of its own, beside the one the main thread runs."""
    def __init__(self,name,work):
        self.name,self.work=name,work
        self.lock=threading.Lock();self.stopped=False;self.tree=None;self.made=None;self.error=None
        self.thread=threading.Thread(target=self.go,name=name,daemon=True)
    def go(self):
        LANE.name,LANE.side=self.name,self
        try:self.made=self.work()
        except BaseException as error:self.error=error
        finally:
            with LOG_LOCK:
                if BOARD:BOARD.done(self.name)
    def started(self,start):
        """A command's process, started unless the part was stopped."""
        with self.lock:
            if self.stopped:raise Stopped()
            process=start();self.tree=Tree(process);return process,self.tree
    def wait(self):
        """What the part made, or its error raised here."""
        while self.thread.is_alive():self.thread.join(.2)   # short waits: Ctrl+C gets in
        if self.error:raise self.error
        return self.made
    def stop(self):
        with self.lock:
            self.stopped=True
            if self.tree:self.tree.stop()
        self.thread.join(30)

def beside(main,side,first):
    """Two parts of the setup at the same time, (name, work) each: main's here, side's on a thread; (what main
    made, what side made). main holds the steps that stop the setup when they fail: side is then stopped with
    everything it started, before the error goes on; so it is on Ctrl+C. first: the name of the part the
    window shows first."""
    global BOARD
    BOARD=Board(sorted((main[0],side[0]),key=lambda name:name!=first))
    other=Side(*side);LANE.name=main[0]
    log_line(f'At the same time from here: {main[0]}, {side[0]}')
    try:
        other.thread.start()
        made=main[1]()
        with LOG_LOCK:BOARD.done(main[0])
        return made,other.wait()
    except BaseException:
        other.stop();raise
    finally:
        LANE.name=None;BOARD=None

def cores():
    """The logical cores this process may use."""
    return getattr(os,'process_cpu_count',os.cpu_count)() or 1

def memory():
    """The computer's memory in GB, 0 when it cannot be read."""
    try:
        if WINDOWS:
            class Status(ctypes.Structure):
                _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in
                          ('total','free','total_page','free_page','total_virtual','free_virtual','extended')]
            status=Status();status.length=ctypes.sizeof(status)
            return status.total/2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else 0
        return os.sysconf('SC_PAGE_SIZE')*os.sysconf('SC_PHYS_PAGES')/2**30
    except (AttributeError,OSError,ValueError):return 0

def side_by_side():
    """Two parts of the setup at the same time: on 8 logical cores and about 12 GB or more. Under that one part
    fills the cores alone, and the other would only take memory. TEKKEN3_SETUP_SIDE_BY_SIDE=0 or 1 decides instead."""
    asked=os.environ.get('TEKKEN3_SETUP_SIDE_BY_SIDE','')
    return asked=='1' if asked in ('0','1') else cores()>=8 and memory()>=11

def run(command, *, environment=None, directory=ROOT, friendly='Setup could not finish.', timeout=None, only_code=None,
        progress='Preparing game files'):
    """friendly: the message for a failure; with only_code, for that exit code
    only, and any other failure shows the last line of the command's output.
    progress: the words before a build's step counter. A compiler error in
    the output is named in the message (B164: the log of a failed build is
    hundreds of lines long)."""
    log_line('RUN '+subprocess.list2cmdline([str(x) for x in command]))
    started=time.monotonic();STATE.mkdir(exist_ok=True)
    start=lambda:subprocess.Popen([str(x) for x in command],cwd=directory,env=environment,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    side=getattr(LANE,'side',None)
    if side:process,tree=side.started(start)
    else:process=start();tree=Tree(process)
    # The log opened once for the command's output (a build writes thousands of lines), a line at a time.
    with (STATE/'setup.log').open('a',encoding='utf-8') as log,process:
        try:
            # The launcher's Windows Job owns this worker and all its children.
            last=0;tail='';first_error=None
            for line in process.stdout:
                with LOG_LOCK:log.write(log_text(line.rstrip()));log.flush()
                if line.strip():tail=line.strip()
                if first_error is None:first_error=compiler_error(line)
                match=re.match(r'\[(\d+)/(\d+)\]',line)
                if match and time.monotonic()-last>.25:
                    emit(detail=progress+': '+match[1]+' / '+match[2]);last=time.monotonic()
            code=process.wait(timeout=timeout)
        except BaseException:tree.stop();raise   # Ctrl+C: nothing it started is left behind
        tree.ended()
    if side and side.stopped:
        log_line(f'Stopped with the setup after {duration(time.monotonic()-started)}');raise Stopped()
    log_line(f'Exit code {code} after {duration(time.monotonic()-started)}')
    if code and only_code is not None and code!=only_code:
        raise SetupError(f'Setup stopped: {tail[-300:]} (details in {STATE/"setup.log"})')
    if code:raise SetupError(with_first_error(friendly,first_error))

def compiler_error(line):
    """'file.cpp: error' from a GCC / Clang error line ('path:12:3: error: text'), else None."""
    match=re.match(r'\s*(.+?):\d+(?::\d+)?: (?:fatal )?error: (.+)',line)
    if not match:return None
    return f'{Path(match[1]).name}: {match[2].strip()[:160]}'

def with_first_error(friendly,first_error):
    """The friendly message with the first compiler error, before 'Open the setup log'."""
    if not first_error:return friendly
    said=f'The first error is in {first_error}'
    head,mark,rest=friendly.partition(' Open the setup log')
    return f'{head} {said}.{mark}{rest}' if mark else f'{friendly} {said}.'

def download(spec):
    cache=STATE/'downloads';cache.mkdir(parents=True,exist_ok=True)
    path=cache/spec['filename']
    if path.is_file() and digest(path)==spec['sha256']:return path
    temp=path.with_suffix(path.suffix+'.part')
    request=urllib.request.Request(spec['url'],headers={'User-Agent':'Tekken3-Easy-Setup/'+RELEASE})
    try:
        with urllib.request.urlopen(request,timeout=60) as response,temp.open('wb') as out:
            total=int(response.headers.get('Content-Length',spec['size']));received=0;last=0
            h=hashlib.sha256()
            while True:
                block=response.read(1024*1024)
                if not block:break
                out.write(block);h.update(block);received+=len(block)
                if received>spec['size']:raise SetupError('A tool download has an unexpected size. Please retry.')
                if time.monotonic()-last>.25:
                    emit(detail=f'{received/1048576:.0f} / {total/1048576:.0f} MB downloaded');last=time.monotonic()
    except (OSError,urllib.error.URLError) as error:
        log_line(str(error));raise SetupError('The download was interrupted. Check your connection and click Try again.') from error
    if received!=spec['size'] or h.hexdigest()!=spec['sha256']:
        raise SetupError('A downloaded tool failed its integrity check. Click Try again to download it again.')
    temp.replace(path)
    return path

def safe_extract(archive,destination):
    destination=destination.resolve();destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        seen=set();total=0
        for info in z.infolist():
            name=info.filename.replace('\\','/')
            relative=Path(name);windows=PureWindowsPath(name)
            target=(destination/relative).resolve()
            total+=info.file_size
            if (windows.drive or relative.is_absolute() or '..' in relative.parts or ':' in name
                or destination not in target.parents or name.casefold() in seen
                or (info.external_attr>>16)&0o170000==0o120000 or total>3*1024**3):
                raise SetupError('An unsafe tool archive was rejected.')
            seen.add(name.casefold())
        for info in z.infolist():
            target=destination/info.filename.replace('\\','/')
            if info.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as source,target.open('wb') as out:shutil.copyfileobj(source,out)

def installed(name,hint):
    found=shutil.which(name)
    if not found:raise SetupError(f'{name} is missing. {hint}')
    return found

def tools_unpacked(folder=None):
    """The Windows build tools are unpacked, this version of them."""
    folder=folder or STATE/'tools/toolchain-1.0.10'
    return (load_json(folder/'.ready.json').get('archive_sha256')==LOCK['toolchain']['sha256']
            and all((folder/'bin'/name).is_file() for name in ('cmake.exe','clang.exe','clang++.exe','ninja.exe')))

def tools_download():
    """The MB the setup downloads for the Windows build tools, 0 when they are here (unpacked, or their archive)."""
    if not WINDOWS or tools_unpacked():return 0
    cached=STATE/'downloads'/LOCK['toolchain']['filename']
    if cached.is_file() and cached.stat().st_size==LOCK['toolchain']['size']:return 0
    return round(LOCK['toolchain']['size']/1e6)

def tools():
    """Windows: the pinned compiler pack (no installation). macOS / Linux:
    the installed cmake, ninja and compiler (brew install cmake ninja sdl3,
    xcode-select --install; on Linux, Setup Tekken 3.sh names the packages); None."""
    if not WINDOWS:
        mac=sys.platform=='darwin'
        if not mac:
            # launcher/linux_deps.sh: what is missing, and the command that installs it on this distribution.
            check=subprocess.run(['bash','-c','. launcher/linux_deps.sh && linux_deps'],cwd=ROOT,capture_output=True,text=True)
            if check.returncode:raise SetupError((check.stdout+check.stderr).strip() or 'The build tools are missing.')
        for name in ('cmake','ninja'):installed(name,'On macOS: brew install cmake ninja sdl3' if mac else 'Run Setup Tekken 3.sh in a terminal: it names the packages to install.')
        if not (shutil.which('cc') or shutil.which('clang')):
            raise SetupError('No C compiler. '+('On macOS: xcode-select --install' if mac else 'Run Setup Tekken 3.sh in a terminal: it names the packages to install.'))
        return None
    folder=STATE/'tools/toolchain-1.0.10'
    marker=folder/'.ready.json'
    if not tools_unpacked(folder):
        cached=STATE/'downloads'/LOCK['toolchain']['filename']
        if not ALLOW_DOWNLOADS and not (cached.is_file() and digest(cached)==LOCK['toolchain']['sha256']):
            raise SetupError(f"The build tools for Windows (Clang, CMake and Ninja, {LOCK['toolchain']['size']/1e6:.0f} MB from GitHub) "
                             'are not on this PC yet. Run the setup again with --allow-downloads to download them, once.')
        emit(message='Getting the setup tools',detail='This only happens the first time.')
        archive=download(LOCK['toolchain'])
        emit(message='Unpacking the setup tools',detail='No system installation is needed.')
        safe_extract(archive,folder)
        if not (folder/'bin/cmake.exe').is_file():raise SetupError('The downloaded tools could not be prepared.')
        save_json(marker,{'archive_sha256':LOCK['toolchain']['sha256']})
    return folder

def prepare_textures():
    from PIL import Image
    emit(message='Preparing the included mods',detail='Skins and outfit gallery.')
    for record in load_json(ROOT/'tools/data/texture_payloads.json'):
        target=ROOT/record['path'];png=target.with_suffix('.png')
        if target.is_file() and digest(target)==record['sha256']:continue
        if digest(png)!=record['png_sha256']:raise SetupError('A bundled texture is damaged. Extract the download again.')
        with Image.open(png) as image:
            image=image.convert('RGBA')
            if record.get('crop'):image=image.crop(record['crop'])
            data=b'HDRGBA01'+struct.pack('<II',*image.size)+image.tobytes()
        if hashlib.sha256(data).hexdigest()!=record['sha256']:raise SetupError('A texture could not be prepared correctly.')
        temp=target.with_suffix('.tmp');temp.write_bytes(data);temp.replace(target)

def msf(text):
    m,s,f=(int(x) for x in text.split(':'));return (m*60+s)*75+f

def cue_for(disc):
    """A .bin chosen in place of its .cue: the .cue beside it that names it, if
    any. A single-file dump holds every track, and only its .cue says where
    track 1 (the one verified) ends."""
    if disc.suffix.lower()!='.bin':return disc
    for cue in sorted(disc.parent.glob('*.cue'))+sorted(disc.parent.glob('*.CUE')):
        try:text=cue.read_text(encoding='utf-8',errors='replace')
        except OSError:continue
        if any(m.lower()==disc.name.lower() for m in re.findall(r'FILE\s+"([^"]+)"',text,flags=re.I)):return cue
    return disc

def cue_image(cue):
    """The image of a .cue's first track (the one verified), there or not; None when the .cue names none."""
    found=re.search(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))',cue.read_text(encoding='utf-8',errors='replace'),flags=re.I|re.M)
    return cue.parent/(found[1] or found[2]) if found else None

def single_bin(disc):
    """A .cue whose tracks all sit in one .bin (a single-file dump): write one
    .bin per track, as the supported (Redump) set has them, and their .cue.
    A track's file starts at its INDEX 00 (pregap on the disc), else INDEX 01."""
    if disc.suffix.lower()!='.cue':return disc
    lines=disc.read_text(encoding='utf-8',errors='replace').splitlines()
    files=[l for l in lines if l.strip().upper().startswith('FILE')]
    image=cue_image(disc)
    if len(files)!=1 or not image or not image.is_file():return disc   # validate_disc says what is missing
    tracks=[]
    for line in lines:
        w=line.split()
        if not w:continue
        if w[0].upper()=='TRACK':tracks.append(dict(number=int(w[1]),kind=w[2],index={},pregap=None))
        elif w[0].upper()=='INDEX' and tracks:tracks[-1]['index'][int(w[1])]=msf(w[2])
        elif w[0].upper()=='PREGAP' and tracks:tracks[-1]['pregap']=w[1]
    if len(tracks)<2:return disc
    size=image.stat().st_size//2352
    out=STATE/'disc-tracks';out.mkdir(parents=True,exist_ok=True)
    stem=image.stem;cue=[]
    starts=[t['index'].get(0,t['index'][1]) for t in tracks]+[size]
    emit(message='Preparing your disc',detail='Splitting the single-file dump into its tracks.')
    with image.open('rb') as src:
        for n,t in enumerate(tracks):
            name=f'{stem} (Track {t["number"]}).bin';src.seek(starts[n]*2352)
            with (out/name).open('wb') as dst:
                left=(starts[n+1]-starts[n])*2352
                while left:block=src.read(min(left,1<<24));dst.write(block);left-=len(block)
            cue+=[f'FILE "{name}" BINARY',f'  TRACK {t["number"]:02d} {t["kind"]}']
            if t['pregap']:cue.append(f'    PREGAP {t["pregap"]}')
            for i,at in sorted(t['index'].items()):
                r=at-starts[n];cue.append(f'    INDEX {i:02d} {r//4500:02d}:{r//75%60:02d}:{r%75:02d}')
    path=out/f'{stem}.cue';path.write_text('\n'.join(cue)+'\n',encoding='utf-8')
    return path

REQUIRED=('psxrecomp/psxrecomp_cli.py','psxrecomp/tools/sdk_progress.py','psxrecomp/runtime','psxrecomp/recompiler/CMakeLists.txt',
          'recomp-ui','tools/ttt1_import.py','tools/ttt1_setup.py','tools/ttt1_import_version.py','src','mods','CMakeLists.txt','game.toml')

def complete():
    """A partly extracted download (an interrupted unzip, an antivirus, or
    Windows' 260-character path limit) fails later with a confusing error."""
    missing=[p for p in REQUIRED if not (ROOT/p).exists()]
    if missing:raise SetupError('This folder is incomplete (missing: '+', '.join(missing[:4])+'). Extract the whole download again '
                                '(on Windows, to a short path such as C:\\Games, with 7-Zip or git clone), then run the setup again.')

# Mods removed from the game since an earlier release. An update unpacked over
# the older folder keeps their files, and an enabled package whose plugin is no
# longer built stops the launcher's Play (B86, GH#108, GH#137).
RETIRED_SOURCES=('mods/preloaded/packages/tekken3.visual.forest-hd','mods/assets/forest-hd',
                 'mods/preloaded/packages/tekken3.visual.jin-ttt1-hit-effect')
RETIRED_STAGED=('mods/packages/tekken3.visual.forest-hd','mods/forest-hd',
                'mods/packages/tekken3.visual.jin-ttt1-hit-effect','mods/jin-ttt1-hit-effect')

def remove_retired():
    gone=[p for p in [ROOT/p for p in RETIRED_SOURCES]+[BUILD/p for p in RETIRED_STAGED] if p.exists()]
    for path in gone:remove_tree(path,best_effort=True)
    if gone:log_line('Removed, no longer part of the game: '+', '.join(p.relative_to(ROOT).as_posix() for p in gone))

# An update unpacked over the older folder dates each file as its ZIP entry:
# the date of the release's commit (git archive, tools/release/export.py). An
# install set up after that date has objects newer than these sources, and
# Ninja linked the new files' objects with the old ones (B97: undefined symbol
# __wrap_func_8002A40C, tekken3_arcade_stages_source_ready...). Before each
# build, every file whose content changed since the last check (.setup/
# sources.json: size, date, SHA-256) is dated now, newer than any object built
# so far, in build-release/ as in build-android/; with no record yet (an
# install set up before this check), all of them. Not what the setup and the
# builds make, nor the player's ROMs and discs (.gitignore), nor the add-ons'
# folders (their authors' files, their own repositories), nor the release's Python
# (runtime/python*; the sources in runtime/deps are built, so they count).
NOT_SOURCES=('.git','.setup','.runtime','runtime/python*','build*','disc','generated','workspace','saves','out','dist','toolchain','export','addons/*',
             'psxrecomp/generated','psxrecomp/recompiler/build*','Tekken 3 Expanded*','*.apk',
             '*.zip','*.7z','*.cue','*.iso','*.chd')

def source_files():
    """{path relative to ROOT: Path} of the files a build may read."""
    found={}
    for folder,dirs,files in os.walk(ROOT):
        here=Path(folder).relative_to(ROOT).as_posix()
        name=lambda n:n if here=='.' else f'{here}/{n}'
        skip=lambda n:n=='__pycache__' or any(fnmatch.fnmatchcase(name(n),p) for p in NOT_SOURCES)
        dirs[:]=[d for d in dirs if not skip(d)]
        found.update((name(f),Path(folder)/f) for f in files if not skip(f))
    return found

def date_changed_sources():
    record_path=STATE/'sources.json'
    old=load_json(record_path);record={};changed=[]
    for name,path in sorted(source_files().items()):
        try:
            info=path.stat();seen=old.get(name)
            if seen and seen[:2]==[info.st_size,info.st_mtime_ns]:record[name]=seen;continue
            sha=digest(path)
            if not seen or seen[2]!=sha:os.utime(path);changed.append(name);info=path.stat()
            record[name]=[info.st_size,info.st_mtime_ns,sha]
        except OSError as error:log_line(f'{name}: not checked for changes ({error})')
    save_json(record_path,record)
    if changed:log_line(f'Dated now, to be compiled again: {len(changed)} changed file(s)'
                        +(' (no record of an earlier check: all of them)' if not old else ': '+', '.join(changed[:8])+(' ...' if len(changed)>8 else '')))

def sources_changed():
    """ready()'s check (B190): a file of the last build's record (.setup/sources.json, made by
    date_changed_sources before each build) whose content differs now. A fix unpacked over an
    install of the same release changes no version stamp: without this the launcher started the
    old executable. Only the recorded files: what the game writes beside them (reports, dumps)
    and files added since are not sources of the build in place. No record (an install set up
    before the record existed): nothing to compare, as before."""
    record=load_json(STATE/'sources.json')
    for name,seen in record.items():
        if not name.startswith(('src/','launcher/','tools/','psxrecomp/','recomp-ui/','native/','mods/','seeds/')) and \
           name not in ('CMakeLists.txt','game.toml','symbols.toml','codegen_setup.c','codegen_setup.h','framework_pins.txt'):
            continue
        path=ROOT/name
        try:info=path.stat()
        except FileNotFoundError:continue
        if [info.st_size,info.st_mtime_ns]==seen[:2]:continue
        if info.st_size!=seen[0] or digest(path)!=seen[2]:return True
    return False

def region_found(disc):
    """(launcher/disc_regions.py's entry of the European or Japanese disc a .cue names, its data track), else (None, None)."""
    if disc.suffix.lower()!='.cue' or not disc.is_file():return None,None
    if str(ROOT/'launcher') not in sys.path:sys.path.insert(0,str(ROOT/'launcher'))
    import disc_regions
    name=re.search(r'FILE\s+"([^"]+)"',disc.read_text(encoding='utf-8',errors='replace'),flags=re.I)
    if not name:return None,None
    track1=disc.parent/name[1]
    return disc_regions.identify(track1),track1

def other_region(disc):
    """The European (SCES-01237) or Japanese (SLPS-01300) disc: its data track
    converted to the one the game is generated from (launcher/disc_regions.py),
    in .setup/disc-converted, with a .cue naming it and the disc's own audio
    tracks. Any other .cue (the USA disc, or one verify-disc then rejects)
    comes back unchanged."""
    found,track1=region_found(disc)
    if not found:return disc
    import disc_regions
    lines=disc.read_text(encoding='utf-8',errors='replace').splitlines()
    emit(message='Preparing your disc',detail=f'{found["name"]} ({found["serial"]}): converting it for the game (under a minute).')
    target=STATE/'disc-converted'/'Tekken 3 (USA) (Track 1).bin'
    try:disc_regions.apply(found['path'],track1,target)
    except (OSError,disc_regions.PatchError) as error:
        log_line(f'{found["serial"]}: {error}')
        raise SetupError(f'Your {found["name"]} disc could not be converted ({error}). Open the setup log for details, then click Try again.') from error
    log_line(f'{found["serial"]} disc converted: {target}')
    out=[];first=True
    for line in lines:
        m=re.search(r'FILE\s+"([^"]+)"',line,flags=re.I)
        if m:
            name=target.name if first else str(Path(m[1]) if Path(m[1]).is_absolute() else (disc.parent/m[1]).resolve())
            line=f'FILE "{name}" BINARY';first=False
        out.append(line)
    cue=target.parent/'Tekken 3 (USA).cue'
    cue.write_text('\n'.join(out)+'\n',encoding='utf-8')
    return cue

def validate_disc(disc,updating=False):
    if not disc.is_file():
        if updating:raise WrongInput('disc',f'This update needs your Tekken 3 disc image again: it is no longer at {disc}. Choose it, then click Try again.')
        raise WrongInput('disc','Choose your Tekken 3 PS1 disc image first (USA, Europe or Japan).')
    emit(message='Checking your game files',detail='Checking the supported disc revision.')
    wrong='This disc does not match a supported Tekken 3 release: USA (SLUS-00402), Europe (SCES-01237) or Japan (SLPS-01300). '\
          'Choose its CUE or BIN file, with all tracks present.'
    if disc.suffix.lower()=='.cue':   # its .bin renamed, or left behind when the .cue was copied (B240)
        image=cue_image(disc)
        if not image:raise WrongInput('disc',wrong)
        if not image.is_file():
            raise WrongInput('disc',f'The disc image your .cue file names, {image.name}, is not there. Put the .cue file and its .bin files in the same folder.')
    try:run([sys.executable,ROOT/'psxrecomp/psxrecomp_cli.py','verify-disc','--project-root',ROOT,'--config',ROOT/'game.toml','--disc',disc],
            friendly=wrong,only_code=3)   # psxrecomp_cli: 3 = digest mismatch, 1 = an error of its own
    except SetupError as error:
        if str(error).startswith(wrong[:60]):raise WrongInput('disc',str(error)) from error
        raise

def check_disc(disc):
    """validate_disc for a disc this setup does not read (B240: the game is generated already): the same
    verdict, without the conversion of a European or Japanese disc, and no copy of its tracks left."""
    tracks=STATE/'disc-tracks';there=tracks.exists()
    try:
        if disc.is_file():disc=single_bin(cue_for(disc))
        if not region_found(disc)[0]:validate_disc(disc)
    finally:
        if not there:remove_tree(tracks,best_effort=True)

TTT1_SETS='tektagt (World C1), tektagtuc1 (US C1), tektagtub (US B) or tektagtjc1 (Japan C1), non-merged'

def validate_ttt1(ttt,updating=False):
    if not ttt.is_file():
        if updating:raise WrongInput('ttt-rom',f'Updating the TTT1 characters needs your tektagt.zip again: it is no longer at {ttt}. Choose it, then click Try again.')
        raise WrongInput('ttt-rom',"Choose your TTT1 arcade ZIP, or turn off Include Tekken Tag Tournament Content.")
    if str(ROOT/'tools') not in sys.path:sys.path.insert(0,str(ROOT/'tools'))
    import arcade_model_probe as probe
    definitions=load_json(probe.MANIFEST)['sets']
    try:probe.reconstruct(ttt,definitions[probe.ttt_set(ttt)])
    except (ValueError,zipfile.BadZipFile,OSError) as error:
        log_line(str(error));raise WrongInput('ttt-rom',f'The arcade ZIP does not match a supported set. The TTT1 characters need {TTT1_SETS}.') from error

def ttt1_zip_problem(ttt):
    """Why tektagt.zip cannot be read again after the TTT1 import (B203: the DR models read it), in the
    player's words, or None. Quick: the ZIP's directory, the program ROMs of a supported set by CRC
    (validate_ttt1 checks every chip before an import)."""
    # An empty field reaches prepare as the current folder (Path('').resolve()).
    if not str(ttt or '').strip() or Path(ttt).is_dir():return 'None is given.'
    if not Path(ttt).is_file():return 'It is no longer there (moved, renamed or deleted).'
    if str(ROOT/'tools') not in sys.path:sys.path.insert(0,str(ROOT/'tools'))
    import arcade_model_probe as probe
    try:
        sets=load_json(probe.MANIFEST)['sets']
        with zipfile.ZipFile(ttt) as z:crcs={f'{i.CRC:08x}' for i in z.infolist() if not i.is_dir()}
    except (OSError,zipfile.BadZipFile,KeyError):return 'It cannot be read as a ZIP file (damaged, or not a ZIP).'
    program=lambda name:{s['crc32'] for r in sets[name]['regions'] if r['name']=='maincpu:rom' for s in r['loads']}
    if not any(program(name)<=crcs for name in probe.TTT_SETS):return 'Its program ROMs are not those of a supported Tekken Tag Tournament set.'
    return None

# tekken3.zip's program ROMs, TET2/VER.E1 (tet2vere1.2e, .2j), by CRC as MAME
# finds them: sets from older MAME versions give the same chips other names.
TEKKEN3_PROGRAM={0x7ded5461,0x25c96e1e}

def tekken3_supported(path):
    try:
        with zipfile.ZipFile(path) as z:return TEKKEN3_PROGRAM<={i.CRC for i in z.infolist()}
    except (OSError,zipfile.BadZipFile):return False

def tekken3_problem(path):
    """Why tekken3.zip is not supported, in the player's words."""
    if not Path(path).is_file():return 'It is no longer there (moved, renamed or deleted).'
    try:
        with zipfile.ZipFile(path) as z:names=[Path(i.filename).name.lower() for i in z.infolist()]
    except (OSError,zipfile.BadZipFile):return 'It cannot be read as a ZIP file (damaged, or not a ZIP).'
    # TET1's program ROMs (tet1vere.2e, .2j), the revision before TET2.
    if any(re.fullmatch(r'tet1ver.*\.2[ej]',n) for n in names):return 'It is the TET1 revision of Tekken 3 arcade, not TET2/VER.E1.'
    return 'Its program ROMs are not those of Tekken 3 arcade TET2/VER.E1.'

# The framework's POST_BUILD empties build-release/mods at every link of the
# game (psxrecomp/runtime/runtime.cmake) before the catalogues are staged
# again, from workspace/ only. An update that rebuilds would lose the player's
# mod settings (state.toml, the launcher's Mods page) and, workspace/ freed,
# what the setup made beside the game. They are moved aside for the build
# (build-release/mods.kept), and those the build did not stage again are moved
# back; a build cut short leaves them there for the next attempt.
MODS_KEPT=BUILD/'mods.kept'
MOD_DATA=('state.toml',*CONTENT.installed_names())

def restore_mods():
    if not MODS_KEPT.is_dir():return
    mods=BUILD/'mods';mods.mkdir(parents=True,exist_ok=True)
    back=[n for n in MOD_DATA if (MODS_KEPT/n).exists() and not (mods/n).exists()]
    for name in back:(MODS_KEPT/name).replace(mods/name)
    if back:log_line('Kept across the build: mods/'+', mods/'.join(back))
    remove_tree(MODS_KEPT,best_effort=True)

class kept_mods:
    def __enter__(self):
        restore_mods()            # an earlier build cut short
        MODS_KEPT.mkdir(parents=True,exist_ok=True)
        for name in MOD_DATA:
            if (BUILD/'mods'/name).exists():(BUILD/'mods'/name).replace(MODS_KEPT/name)
        return self
    def __exit__(self,*error):
        restore_mods()
        return False

# Add-ons: addons/<id>/addon.cmake, built into the game by CMakeLists.txt.
# Each may name a setup step in that file,
# set(TEKKEN3_ADDON_SETUP <script>), run here before the build with
# --no-build: it makes what the add-on needs; the build is the game's.
ADDONS=ROOT/'addons'

def addons():
    """[(id, folder)] of the add-ons in addons/, by id."""
    if not ADDONS.is_dir():return []
    return [(d.name,d) for d in sorted(ADDONS.iterdir()) if (d/'addon.cmake').is_file()]

def addon_setup(folder):
    """The add-on's setup step (TEKKEN3_ADDON_SETUP in its addon.cmake), or None."""
    text=(folder/'addon.cmake').read_text(encoding='utf-8',errors='replace')
    match=re.search(r'^\s*set\(\s*TEKKEN3_ADDON_SETUP\s+"?([^")\s]+)"?\s*\)',text,re.M)
    return folder/match[1] if match else None

def addons_signature():
    """What the build took from the add-ons: each one's id and addon.cmake.
    A change (an add-on added, removed or updated) asks for the setup again."""
    return [[name,digest(folder/'addon.cmake')] for name,folder in addons()]

def prepare_addons(env):
    """Each add-on's setup step; the ids whose step failed, or that --skip-addon
    names (SKIP_ADDONS), left out of the build."""
    skip=[]
    for name,folder in addons():
        if name in SKIP_ADDONS:
            log_line(f'Add-on {name}: left out of the build (--skip-addon)');skip.append(name);continue
        script=addon_setup(folder)
        if not script:continue
        emit(message=f'Preparing the add-on {name}',detail=f'Its own setup step ({script.relative_to(ROOT).as_posix()}).')
        try:
            if not script.is_file():raise SetupError(f'{script} is missing')
            run([sys.executable,'-u',script,'--no-build'],environment=env,directory=folder,
                friendly=f'The add-on {name} could not finish its setup.')
        except SetupError as error:
            log_line(f'Add-on {name}: left out of the build ({error})')
            skip.append(name)
    return skip

def forget_project_include():
    """An add-on's developer build (before the hook) kept its include in the
    build's cache and may have renamed symbols in the game's objects: those
    objects go, compiled again as the game's own."""
    cache=BUILD/'CMakeCache.txt'
    try:text=cache.read_text(encoding='utf-8',errors='replace')
    except OSError:return
    match=re.search(r'^CMAKE_PROJECT_INCLUDE:\w+=(.+)$',text,re.M)
    if not match or not match[1].strip():return
    gone=0
    for state in BUILD.glob('*chain_state.json'):
        for objects in load_json(state).values():
            for obj in objects if isinstance(objects,list) else []:
                try:Path(obj).unlink();gone+=1
                except OSError:pass
        state.unlink(missing_ok=True)
    log_line(f'Dropped the developer include {match[1].strip()} from the build ({gone} object(s) to compile again)')

def forget_moved_build():
    """An install folder moved or renamed after a build (GH#247): CMake refuses
    the cache written at the old path ("CMakeCache.txt directory ... is
    different"). The cache and CMakeFiles/ go, the build configures again at
    the new path; mods.kept and the game's data are not touched."""
    cache=BUILD/'CMakeCache.txt'
    try:text=cache.read_text(encoding='utf-8',errors='replace')
    except OSError:return
    match=re.search(r'^CMAKE_CACHEFILE_DIR:\w+=(.+)$',text,re.M)
    if not match:return
    old=match[1].strip()
    same=lambda a,b:os.path.normcase(os.path.normpath(str(a)))==os.path.normcase(os.path.normpath(str(b)))
    if same(old,BUILD):return
    cache.unlink(missing_ok=True)
    remove_tree(BUILD/'CMakeFiles',best_effort=True)
    log_line(f'The build was configured in {old}: the install folder moved, the build configures again in {BUILD}')

# The sources CMake downloads during the build (psxrecomp/runtime: libchdr always, SDL3 and zlib when
# the system has none), which the release brings in runtime/deps (tools/release/runtime.py): by their
# FetchContent name. Given, CMake takes them there and downloads nothing.
BUNDLED_SOURCES={'libchdr':'PSX_LIBCHDR','SDL3':'SDL3','zlib':'PSX_ZLIB'}

def bundled_sources():
    """CMake's FETCHCONTENT_SOURCE_DIR_<NAME> options for the sources in runtime/deps."""
    return [f'-DFETCHCONTENT_SOURCE_DIR_{name}='+(ROOT/'runtime/deps'/folder).as_posix()
            for folder,name in BUNDLED_SOURCES.items() if (ROOT/'runtime/deps'/folder/'CMakeLists.txt').is_file()]

def build_game(toolchain,env,include_ttt1,skip_addons=()):
    cmake=toolchain/'bin/cmake.exe' if toolchain else shutil.which('cmake')
    emit(message='Preparing the game to build',detail='First setup can take several minutes.')
    forget_moved_build()
    forget_project_include()
    # Setup explicitly configures on every attempt, after generation/import.
    # Skip Ninja's automatic regeneration checks: future-dated archive inputs
    # otherwise keep build.ninja dirty even after 100 successful regenerations.
    # This is local to Easy Setup; ordinary source builds keep their defaults.
    args=[cmake,'-S',ROOT,'-B',BUILD,'-G','Ninja','-DCMAKE_BUILD_TYPE=Release',
          '-DCMAKE_SUPPRESS_REGENERATION=ON','-DPython3_EXECUTABLE='+sys.executable]
    if toolchain:
        args+=['-DCMAKE_C_COMPILER='+str(toolchain/'bin/clang.exe'),'-DCMAKE_CXX_COMPILER='+str(toolchain/'bin/clang++.exe'),
               '-DCMAKE_MAKE_PROGRAM='+str(toolchain/'bin/ninja.exe'),'-DPSX_STATIC_RUNTIME=ON']
    args+=['-DPSX_DEBUG_TOOLS=OFF','-DPSX_DEBUG_SERVER_LITE=OFF','-DPSX_NETPLAY=OFF',
          '-DPSXRECOMP_BIOS_STEMS=OpenBIOS','-DPSXRECOMP_FORCE_SETUP_HOST=OFF','-DPSXRECOMP_REQUIRE_GAME_C=ON',
          '-DTEKKEN3_TTT1_CHARACTERS='+('ON' if include_ttt1 else 'OFF'),
          '-UCMAKE_PROJECT_INCLUDE','-DTEKKEN3_ADDONS_SKIP='+';'.join(skip_addons),
          # install_roster() puts the catalogue beside the game: the build does not read it, the DR import may be writing it.
          '-DTEKKEN3_CONTENT_SKIP=ttt1']
    args+=bundled_sources()
    run(args,environment=env,friendly='The build tools could not finish setup. Open the setup log for details, then click Try again.')
    emit(message='Building your game',detail='This is the long part. Next time you can play immediately.')
    run([cmake,'--build',BUILD,'--target','psx-runtime','--parallel',env['CMAKE_BUILD_PARALLEL_LEVEL']],
        environment=env,friendly='The game build stopped. Open the setup log for the specific error, then click Try again. Completed work is kept.')
    # Before 1.2 the game was Tekken_3_Recompiled: never leave it to run stale.
    for old in ('Tekken_3_Recompiled.exe','Tekken_3_Recompiled'):
        try:(BUILD/old).unlink()
        except FileNotFoundError:pass
    fmv_tool(cmake,env)
    if WINDOWS:play_exe(cmake,env)
    elif sys.platform!='darwin':play_linux()

# Unknown's TTT ending is converted from the PS2 disc by tools/ps2/ttt_fmv.c,
# built by the game's CMake project (ttt-fmv) beside the game. Without it the
# ending keeps the game's movie. The Android game set up alone has no PC
# build: the same source compiled on its own (fmv_tool_alone), one C file.
FMV_TOOL=BUILD/('ttt-fmv.exe' if WINDOWS else 'ttt-fmv')
FMV_TOOL_ALONE=STATE/'ttt-fmv'/FMV_TOOL.name

def fmv_tool(cmake,env):
    try:run([cmake,'--build',BUILD,'--target','ttt-fmv'],environment=env,friendly="Unknown's ending converter could not be built.")
    except SetupError as error:log_line(f'ttt-fmv skipped: {error}')

def fmv_tool_alone(toolchain,env):
    """tools/ps2/ttt_fmv.c compiled alone (the Android game set up without the PC game), with the
    compiler the build would use, as the CMake target's Release build. The tool, or None."""
    compiler=(toolchain/'bin/clang.exe') if toolchain else Path(shutil.which('cc') or shutil.which('clang') or 'cc')
    FMV_TOOL_ALONE.parent.mkdir(parents=True,exist_ok=True)
    try:run([compiler,'-O3','-DNDEBUG','-o',FMV_TOOL_ALONE,ROOT/'tools/ps2/ttt_fmv.c',*([] if WINDOWS else ['-lm'])],environment=env,
            friendly="Unknown's ending converter could not be built.")
    except (SetupError,OSError) as error:
        log_line(f'ttt-fmv skipped: {error}')
        return None
    return FMV_TOOL_ALONE

def fmv_converter():
    """The converter this setup has: the PC build's, else the one compiled alone."""
    return next((p for p in (FMV_TOOL,FMV_TOOL_ALONE) if p.is_file()),None)

# Double-click to play, beside the setup script. A convenience only: when one
# cannot be made, the setup script still does the same.
PLAY_EXE=ROOT/'Tekken 3 Expanded.exe'
PLAY_SH=ROOT/'Tekken 3 Expanded.sh'

def play_exe(cmake,env):
    """launcher/bootstrap.c, built by the game's CMake project (tekken3-play):
    in a source build only. The release ships it (tools/release/export.py),
    beside its Python in runtime/, and it may be the program running this."""
    if (ROOT/'runtime').is_dir():return
    try:
        run([cmake,'--build',BUILD,'--target','tekken3-play'],environment=env,friendly='Tekken 3 Expanded.exe could not be built.')
        shutil.copy2(BUILD/'tekken3-play.exe',PLAY_EXE)
    except (SetupError,OSError) as error:log_line(f'Tekken 3 Expanded.exe skipped: {error}')

# macOS and Linux: Tekken 3 Expanded.app and Tekken 3 Expanded.sh are in the
# folder (the release, or the repository), as Tekken 3 Expanded.exe is in the
# Windows release; the setup only adds the Linux applications menu entry.
DESKTOP_ENTRY='''[Desktop Entry]
Type=Application
Name=Tekken 3 Expanded
Comment=Tekken 3 with the Tekken Tag Tournament roster
Exec={exec}
Path={root}
Icon={icon}
Terminal=false
Categories=Game;
'''

def desktop_entry():
    """~/.local/share/applications (XDG_DATA_HOME): the applications menu's entry."""
    home=os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'),'.local/share')
    return Path(home)/'applications/tekken3-expanded.desktop'

def play_linux():
    """The applications menu's entry for Tekken 3 Expanded.sh. Not from the
    command line: a launcher keeps the game in its folder, and nothing outside it."""
    if HEADLESS or not PLAY_SH.is_file():return
    quoted='"'+re.sub(r'(["`$\\])',r'\\\1',str(PLAY_SH))+'"'    # Exec= quoting (Desktop Entry spec)
    try:
        entry=desktop_entry();entry.parent.mkdir(parents=True,exist_ok=True)
        entry.write_text(DESKTOP_ENTRY.format(exec=quoted,root=ROOT,icon=ROOT/'packaging/icon.png'),encoding='utf-8')
        entry.chmod(0o755)
    except OSError as error:log_line(f'Tekken 3 Expanded menu entry skipped: {error}')

# Only the setup and its updates read these: the downloaded tools, the TTT1
# import's work files and the build's object files. generated/ stays: the game
# checks for it at every start (psxrecomp/host/psxrecomp_codegen_host.c), and
# disc/ holds its own copy of the tracks in .setup/disc-tracks.
SPARE_FOLDERS=('.setup/tools','.setup/downloads','.setup/android/downloads','.setup/disc-tracks','workspace')

def spare_files():
    for name in SPARE_FOLDERS:
        if (ROOT/name).is_dir():yield from (p for p in (ROOT/name).rglob('*') if p.is_file())
    if BUILD.is_dir():
        yield from (p for p in BUILD.rglob('*') if p.suffix in ('.o','.obj') and 'CMakeFiles' in p.relative_to(BUILD).parts and p.is_file())

def spare_size():
    total=0
    for path in spare_files():
        try:total+=path.stat().st_size
        except OSError:pass
    return total

def offer_free_space(size):
    """Worth asking, and not declined before."""
    return size>=256*1024**2 and not load_json(STATE/'free-space.json').get('declined')

def free_space_question(size):
    return (f"{size/1024**3:.1f} GB in this folder are only used by the setup and by updates: the downloaded tools, "
            "the TTT1 import's work files and the build's intermediate files. The game does not need them.\n\n"
            "If you delete them, the next update that rebuilds the game can take as long as the first setup "
            "(10 to 15 minutes), and one that imports the TTT1 characters again needs your tektagt.zip again.\n\nDelete them now?")

def decline_free_space():
    save_json(STATE/'free-space.json',{'declined':True})

def ask_free_space(ask=input,say=lambda text:print(text,flush=True)):
    """The terminal setup's last question. Only a typed yes deletes the files.
    No answer keeps them and is not saved as a no: the next setup asks again
    (B236: the question raised EOFError when the input was closed, as NUL is on
    Windows, which passes for a terminal, or Ctrl+D / Ctrl+Z at the question)."""
    size=spare_size()
    if not offer_free_space(size):return
    try:answer=ask(free_space_question(size)+' [y/N] ')
    except EOFError:
        say('');say('No answer: the files are kept. The setup asks again next time.')
        log_line('Terminal setup: free up disk space, no answer (input closed): files kept');return
    if answer.strip().lower()[:1] in ('y','o'):
        say('Freeing up disk space...');free_space()
    else:decline_free_space()

def free_space():
    """Delete spare_files(); the next setup downloads, imports and builds them again."""
    for name in SPARE_FOLDERS:remove_tree(ROOT/name,best_effort=True)
    for path in list(spare_files()):
        try:path.unlink()
        except OSError:pass
    log_line('Freed up disk space: '+', '.join(SPARE_FOLDERS)+' and the build objects deleted')

def game_current():
    """The game was generated by this release: an update only rebuilds it, without the disc."""
    return (load_json(STATE/'ready.json').get('release')==RELEASE and (ROOT/'generated').is_dir()
            and (ROOT/'disc/Tekken 3 (USA).cue').is_file())

def needs(include_ttt1,tekken3=None,cinematics=False):
    """Which of the player's files this setup reads: (disc, TTT1 ROM)."""
    try:rom=include_ttt1 and ttt1_plan(tekken3,cinematics)[0]=='import'
    except Exception:rom=include_ttt1
    return not game_current(),rom

def ttt_disc_supported(path):
    """A Tekken Tag Tournament USA PS2 disc (version 1.00 or 2.00: the same
    music, tools/ps2/ttt_disc.py TABLES) with the endings' music, the stages'
    music (tools/ttt_stages/ps2_music_install.py checks the same), Devil's
    and Angel's laser textures and Unknown's weapons
    (tools/ps2/ttt_laser_install.py)."""
    tools=Path(__file__).resolve().parents[1]/'tools'
    if str(tools) not in sys.path:sys.path.insert(0,str(tools))
    import ttt_cinematics
    try:
        if not ttt_cinematics.music_found(path):return False
    except (OSError,ValueError,StopIteration,IndexError):return False
    if 'ps2_music_install' not in sys.modules:
        import importlib.util
        spec=importlib.util.spec_from_file_location('ps2_music_install',tools/'ttt_stages/ps2_music_install.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        sys.modules['ps2_music_install']=module
    if not sys.modules['ps2_music_install'].found(path):return False
    if 'ttt_laser_install' not in sys.modules:
        import importlib.util
        spec=importlib.util.spec_from_file_location('ttt_laser_install',tools/'ps2/ttt_laser_install.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        sys.modules['ttt_laser_install']=module
    return sys.modules['ttt_laser_install'].found(path)

# The optional files (B85, GH#110): a tekken3.zip or a TTT PS2 disc that this
# setup would read but cannot use is no longer skipped with a line of the log
# only. The window (easy_launcher.py) asks before it starts, the terminal setup
# here: go on without it, or choose another file. tektagt.zip still stops the
# setup (validate_ttt1). A file the setup does not read this time (what it
# makes is already current) is not checked, unless it was just given: another
# one than the last setup's (new_files, B240).
FILE_KEYS=('disc','ttt1','tekken3','ttt_disc','dr_iso')

def known_files():
    """last-inputs.json's form of the files the setup was given before: those of the install here are
    not checked again when nothing is read from them (they may be gone since). The command line
    answers for every file it is given: only those of a finished setup, all accepted, count for it."""
    if HEADLESS:return load_json(STATE/COMPLETE).get('inputs') or {}
    return load_json(STATE/'last-inputs.json') if (STATE/'ready.json').is_file() or (STATE/'android.json').is_file() else {}

def new_files(given,known=None):
    """The keys (FILE_KEYS) of the files given that are not the ones known (known_files). An empty
    field reaches prepare as the current folder."""
    known=known_files() if known is None else known
    return {k for k in FILE_KEYS if given.get(k) and not Path(given[k]).is_dir() and Path(given[k])!=Path(known.get(k) or '')}

TEKKEN3_EXPECTED=('Expected: MAME set tekken3, Tekken 3 (World, TET2/VER.E1), with the program ROMs tet2vere1.2e '
                  '(SHA-1 3a5638c6ad40bfde6e12fdfd6d469f6ea5e9f4fb) and tet2vere1.2j (SHA-1 554d1e42886d6a6c9c5857e9cbd5d7c37d7a6e67), '
                  'under these or older names. A zip with only tet1vere.2e and tet1vere.2j is the TET1 revision: not supported.')
TTT_DISC_EXPECTED=('Expected: Tekken Tag Tournament USA for PS2 (SLUS-20001), version 1.00 or 2.00 (Greatest Hits), '
                   'as a .cue with its .bin, a .bin or an .iso.')

def stages_kept(pc=True):
    """What the game keeps of tekken3.zip's packs without it (B203): an earlier setup's arcade
    stages stay (CMakeLists.txt stages workspace/arcade-stages/pack, and the copy beside the game
    is kept across the build), without what a newer version adds; none made, the PS1 stages."""
    v=arcade_stages_version()
    made=max([v.read_stamp(ARCADE_STAGES_PACKS)]+([v.read_stamp(ARCADE_STAGES_INSTALLED)] if pc else []))
    if made>=v.ARCADE_STAGES_VERSION:return 'the arcade stages and the arcade 2D art an earlier setup made stay'
    if made:return ('the arcade stages an earlier setup made stay, without what this version adds to them '
                    '(the arcade 2D art: HUD lettering, round timer and round marks)')
    return 'the game keeps the PS1 stages and the PS1 HUD'

def tekken3_without(pc=True):
    levels=any(p.is_file() for p in (ROOT/'workspace/difficulty/levels.bin',BUILD/'mods/difficulty/levels.bin'))
    return (stages_kept(pc)+', and '+('the arcade difficulty levels an earlier setup made stay.' if levels
                                       else 'the game keeps its PS1 difficulty levels.'))

def ttt_disc_without(cinematics,pc=True):
    """What the game has without the TTT PS2 disc (B203: not only the music). A copy of this version
    stays (prepare_ttt_ps2_music's keep); an older PS2 effects pack is said: 1.5.x's, which the game
    still reads without the endings' props (B208), or an older one, which it no longer reads
    (src/tekken3_ttt1_ps2_laser.h TEKKEN3_PS2_EFFECTS_PACK_OLDEST)."""
    said=["the PS2 music of the TTT stages an earlier setup made stays" if ttt_ps2_music_made(pc)
          else 'the TTT stages play their arcade music, also with BGM SELECT: REMIXED']
    effects=ttt_ps2_laser_made(pc)
    L=laser_version()
    readable=not effects and (L.readable(TTT_PS2_LASER_PACK) or (pc and not (TTT_PS2_LASER_PACK/'version.txt').exists()
                                                                and L.readable(TTT_PS2_LASER_INSTALLED)))
    if effects or readable:said.append('the PS2 effects an earlier setup made stay')
    else:
        old=max([L.read_stamp(TTT_PS2_LASER_PACK)]+([L.read_stamp(TTT_PS2_LASER_INSTALLED)] if pc else []))
        said.append(("the PS2 effects an earlier setup made are of an older version that this game no longer reads, so " if old else '')
                    +"Devil's and Angel's lasers keep the arcade's yellow beam, the fighters their TTT1 strong-hit "
                     "effects, and Unknown her energy blade")
    if cinematics:
        said.append("TTT Cinematics' endings play over Tekken 3's music"+('' if effects else ", Ganryu's ending has no bouquet,")
                    +" and Unknown's Arcade ending shows the game's own movie")
    return '; '.join(said)+'.'

def optional_problems(include_ttt1,tekken3=None,ttt_disc=None,cinematics=False,pc=True,dr_iso=None,dr_content=None,ttt1=None,new=()):
    """The optional files given that this setup reads and cannot use: a
    list of dicts (key, file, name, path, reason, without, expected; only_said: nothing was given,
    so the command line says it without refusing).
    dr_content: Tekken 5 DR Content ticked; None, as the DR disc given (prepare's rule).
    ttt1: the tektagt.zip given, which the DR models may read again (B203).
    new: new_files' keys, checked even when this setup reads nothing from them (B240)."""
    problems=[]
    if dr_content is None:dr_content=bool(dr_iso)
    cinematics=cinematics and include_ttt1
    if tekken3 and not tekken3_supported(tekken3):
        # Read for the arcade stages, and by an import for the difficulty levels.
        try:needed=not arcade_stages_made(pc) or (include_ttt1 and ttt1_plan(tekken3,cinematics)[0]=='import')
        except Exception:needed=True
        if needed or 'tekken3' in new:problems.append(dict(key='tekken3',file='tekken3.zip',name='Tekken 3 arcade · tekken3.zip',path=str(tekken3),reason=tekken3_problem(tekken3),
            without=tekken3_without(pc),expected=TEKKEN3_EXPECTED))
    # Read for the stages' PS2 music and the PS2 effects, and for the endings' music and Unknown's ending
    # movie at every setup with TTT Cinematics.
    if include_ttt1 and ttt_disc and ('ttt_disc' in new or cinematics or not ttt_ps2_music_made(pc) or not ttt_ps2_laser_made(pc)):
        reason=('It is no longer there (moved, renamed or deleted).' if not Path(ttt_disc).is_file()
                else None if ttt_disc_supported(ttt_disc)
                else 'It is not Tekken Tag Tournament USA (SLUS-20001) for PS2, or the image is incomplete or damaged.')
        if reason:problems.append(dict(key='ttt_disc',file='TTT PS2 disc',name='Tekken Tag Tournament · USA PS2 disc',path=str(ttt_disc),reason=reason,
            without=ttt_disc_without(cinematics,pc),expected=TTT_DISC_EXPECTED))
    # Read only when this version's DR movesets and characters are not made yet, or a
    # partial import is tried again. Without the disc, an older DR import is said too:
    # what it keeps (B85); none made before, that the content ticked will not be in the game.
    # A partial one is said when the import ends (dr_partial).
    # Only with Tekken 5 DR Content ticked: unticked, the DR import is taken out (dr_off).
    if include_ttt1 and dr_content:
        V=dr_tools()[0]
        made=dr_made();folder=ROSTER if ttt1_ready(ROSTER) else INSTALLED
        stamp=V.read_stamp(folder);gone=dr_missing(folder) if stamp else []
        runs=bool(dr_iso) and (not made or bool(gone))        # this setup's DR import reads the disc
        reason=dr_tools()[1].disc_problem(dr_iso) if runs or (dr_iso and 'dr_iso' in new) else None
        if not dr_iso and not made:
            reason=('Your Dark Resurrection movesets and characters were made by an older version of this setup.' if stamp else
                    'Tekken 5 DR Content is ticked, but no disc is given, and it is copied from that disc.')
        try:reimport=ttt1_plan(tekken3,cinematics)[0]=='import'
        except Exception:reimport=False
        if reason:
            problems.append(dict(key='dr_iso',file='Dark Resurrection PSP disc',name='Tekken: Dark Resurrection · USA PSP disc',
                path=str(dr_iso or 'Not given'),reason=reason,
                without=(dr_without()
                         if not stamp or reimport else
                         f'Dark Resurrection stays as an earlier setup made it (version {stamp}; this setup makes version {V.DR_IMPORT_VERSION}).' if not made else
                         'Dark Resurrection stays as it is'+(', without what is missing.' if gone else '.')),
                expected=DR_EXPECTED,only_said=not dr_iso and not stamp))
        # B203: a DR character's model is built from tektagt.zip too, read again by the DR import when
        # the model chain's TTT1 study is not made (a first DR import, or workspace/ deleted). The zip
        # of the tektagt.zip row: moved since the TTT1 import, the character was left out unsaid.
        names=dr_zip_names(include_ttt1,reimport) if runs and not reason else []
        zip_reason=ttt1_zip_problem(ttt1) if names else None
        if zip_reason and dr_zip_noted():zip_reason=None        # the chain finds the import's own
        if zip_reason:
            who=names_and(names);natives=dr_words()[0] if V.NATIVES else []
            page=' The selector has no DARK RESURRECTION page.' if set(names)>=set(dr_words()[1]) else ''
            rest=f' The DR moves of {names_and(natives)} are made.' if natives else ''
            problems.append(dict(key='dr_ttt1',file='tektagt.zip',name=f"TTT1 arcade · tektagt.zip, for {who}'s Dark Resurrection model",
                path=str(ttt1) if zip_reason!='None is given.' else 'Not given',
                reason=zip_reason+f" {who}'s model is built from your PSP disc and from your tektagt.zip,"
                       " read again because this setup makes the model anew.",
                without=f"{who} {'is' if len(names)==1 else 'are'} left out of Dark Resurrection this time.{page}{rest}"
                        f" Choose your tektagt.zip and run the setup again to add {who}.",
                expected=f'Expected: your TTT1 arcade ZIP, {TTT1_SETS}.'))
    return problems

def optional_text(problems):
    """The terminal's question (the window lays out the same parts)."""
    return '\n\n'.join(f"Your {p['file']} (optional): {p['path']}\n  {p['reason']}\n  Without it, {p['without']}\n  {p['expected']}"
                       for p in problems)

# optional_problems' keys as the command line's options (WrongInput).
OPTIONAL_INPUTS={'tekken3':'t3-rom','ttt_disc':'ttt-ps2','dr_iso':'dr-psp','dr_ttt1':'ttt-rom'}

def go_on_without(problems):
    """Each problem in the log and the progress lines. The terminal setup asks
    first: no stops it, to give another file."""
    for p in problems:log_line(f"{p['path']}: {p['reason']} Without it, {p['without']}")
    # The command line never asks: the first file it cannot use is refused (its other problems said
    # before), so a launcher asks for another one, or for the setup without it.
    refused=[p for p in problems if not p.get('only_said')]
    if refused and HEADLESS:
        for p in refused[1:]:emit(message=f"Your {p['file']} cannot be used either",detail=f"{p['reason']} {p['expected']}")
        p=refused[0]
        raise WrongInput(OPTIONAL_INPUTS[p['key']],f"{p['reason']} {p['expected']} Without it, {p['without']}")
    if problems and TEXT and sys.stdin.isatty():
        one=len(problems)==1
        print('\n'+optional_text(problems)+'\n',flush=True)
        try:answer=input(f"Continue without {'it' if one else 'them'}? [y/N] ")
        except EOFError:print('\nNo answer.',flush=True);answer=''   # input closed (B236): stops, as a no
        if answer.strip().lower()[:1] not in ('y','o'):
            raise SetupError(f"Setup stopped. Run it again with another {' and '.join(p['file'] for p in problems)}"
                             f", or without {'it' if one else 'them'}.")
    for p in problems:emit(message=f"Going on without your {p['file']}",detail=f"{p['reason']} Without it, {p['without']}")

def answer_path(answer):
    """A path typed, or dropped on a terminal: without the quotes, backslashes
    or file:// URI the terminal adds."""
    answer=answer.strip()
    if answer.startswith('file://'):
        from urllib.parse import unquote,urlparse
        answer=unquote(urlparse(answer).path)
    elif len(answer)>1 and answer[0]==answer[-1] and answer[0] in '\'"':answer=answer[1:-1]
    elif not WINDOWS:answer=re.sub(r'\\(.)',r'\1',answer)   # GNOME and macOS escape spaces and brackets
    return str(Path(answer).expanduser()) if answer else ''

# The terminal setup (Setup Tekken 3.sh, and Setup Tekken 3.command without Tk):
# the window's files and add-ons, asked in its order (B198, GH#256: the
# terminal asked only for the disc and the two arcade ZIPs, never for the TTT
# PS2 disc, TTT Cinematics or Tekken 5 DR Content). An earlier setup's choices
# are offered again (--choose-files, or an update that stopped).
def ask_inputs(saved=None,ask=input,say=print):
    """prepare's files from the terminal's answers: a dict with disc, ttt1,
    include_ttt1, tekken3, ttt_disc, ttt_cinematics, dr_iso, dr_content."""
    saved=saved or {}
    def question(text):
        try:return ask(text).strip()
        except EOFError:say('');raise SetupError('The setup needs your answers: run it from a terminal.') from None
    def path(text,key,skip='Return to skip',before=None):
        """The answer's path; Return keeps the earlier one (or skips), none leaves it out (None)."""
        before=(saved.get(key) or '') if before is None else before
        hint=f' [Return: {before}; type none to leave it out]' if before and skip else f' [Return: {before}]' if before else f'; {skip}' if skip else ''
        while True:
            answer=question(f'{text}{hint}: ')
            if skip and answer.lower()=='none':return None
            if answer:return answer_path(answer)
            if before or skip:return before
    def yes(text,key):
        before=bool(saved.get(key))
        answer=question(f"{text} [{'Y/n' if before else 'y/N'}] ").lower()[:1]
        return before if not answer else answer in ('y','o')
    inputs=dict(disc=path('Your Tekken 3 PlayStation disc (.cue, .bin or .iso; USA, Europe or Japan)','disc',skip=''),tekken3='',ttt_disc='',
                ttt_cinematics=False,dr_iso='',dr_content=False)
    ttt1=path('Your TTT1 arcade ROM (tektagt.zip) for the Tekken Tag Tournament Content: TTT1 characters, TTT stages and music',
              'ttt1',skip='Return to set up without it',before=saved.get('ttt1','') if saved.get('include_ttt1',True) else '')
    inputs.update(ttt1=ttt1 or '',include_ttt1=bool(ttt1))
    if not ttt1:return inputs
    # Asked with the TTT content only, as the window greys these rows without it (B203: tekken3.zip's
    # stages and 2D art are made without the TTT1 characters by prepare, but no setup was ever run so).
    inputs['tekken3']=path('Optional, your Tekken 3 arcade ROM (tekken3.zip) for the arcade stages, the arcade 2D art '
                           '(HUD lettering, round timer, selector portraits) and the arcade difficulty levels','tekken3') or ''
    inputs['ttt_disc']=path('Optional, your Tekken Tag Tournament USA PS2 disc (.cue, .bin or .iso) for the PS2 music of '
                            "the TTT stages, the PS2 effects (Devil's and Angel's lasers, strong-hit effects, Unknown's weapons) "
                            "and, with TTT Cinematics, the endings' music, Ganryu's bouquet and Unknown's ending movie",'ttt_disc') or ''
    inputs['ttt_cinematics']=yes('Add-on TTT Cinematics, the Tekken Tag Tournament endings?','ttt_cinematics')
    dr_iso=path("Optional, add-on Tekken 5 DR Content (experimental; Devil Jin, Feng and Lili, and Jin's, Paul's, King's, Heihachi's and Nina's DR movesets): "
                'your Tekken: Dark Resurrection USA PSP disc (.iso)','dr_iso',
                skip='Return to keep it as it is, none to turn it off' if saved.get('dr_content') and not saved.get('dr_iso') else 'Return to skip')
    # Return with no disc keeps Tekken 5 DR Content as it was (an earlier DR import stays, as in the window).
    inputs.update(dr_iso=dr_iso or '',dr_content=bool(dr_iso) or (dr_iso is not None and bool(saved.get('dr_content'))))
    return inputs

def terminal_args(inputs):
    """ask_inputs' answers as the setup window's command line (easy_launcher.py, Inputs.backend_args)."""
    if not inputs['include_ttt1']:return [f"--disc={inputs['disc']}",'--no-ttt1']
    args=[f"--disc={inputs['disc']}",f"--ttt1={inputs['ttt1']}"]
    if inputs['tekken3']:args.append(f"--tekken3={inputs['tekken3']}")
    if inputs['ttt_cinematics']:args.append('--ttt-cinematics')
    if inputs['ttt_disc']:args.append(f"--ttt-disc={inputs['ttt_disc']}")
    if inputs['dr_content']:
        args.append('--dr-content')
        if inputs['dr_iso']:args.append(f"--dr-iso={inputs['dr_iso']}")
    return args

def prepare_cinematics(ttt_disc,catalogue=None,out=None):
    """The TTT cinematics beside the installed catalogue (tools/ttt_cinematics.py)."""
    catalogue,out=catalogue or INSTALLED,out or CINEMATICS
    # TTT Cinematics music off: Tekken 3's, even if a PS2 disc gave TTT's before.
    if not ttt_disc:
        try:(out/'ending-music.pcm').unlink()
        except FileNotFoundError:pass
    emit(message="Preparing the TTT cinematics",detail="With the music of TTT's endings from your PS2 disc." if ttt_disc
         else "No Tekken Tag Tournament PS2 disc given: the cinematics play over Tekken 3's music.")
    tool=fmv_converter()
    run([sys.executable,ROOT/'tools/ttt_cinematics.py','--catalogue',catalogue,'--out',out,*(['--ttt-disc',ttt_disc] if ttt_disc else []),
         *(['--fmv-tool',tool] if ttt_disc and tool else [])],
        friendly="The TTT cinematics could not be prepared. Open the setup log for details, then click Try again.")
    # B203: Unknown's ending movie missing with the disc given is said, not only logged; the rest goes on.
    if ttt_disc and not (Path(out)/'unknown-ending.str').is_file():
        why=("its converter could not be built (see the setup log)" if not tool else
             "it was not found where the setup reads it on your PS2 disc "
             "(versions 1.00 and 2.00 of the USA disc both have it)")
        log_line(f"Unknown's ending movie left out: {why}")
        emit(message="Going on without Unknown's ending movie",
             detail=f"Unknown's Arcade ending shows the game's own movie: {why}. The other TTT cinematics are ready.")

def prepare(disc,ttt,include_ttt1,tekken3=None,cinematics=False,ttt_disc=None,android=False,pc=True,dr_iso=None,dr_content=None,known=None):
    """First setup, or an update: generate the game again only for a new
    RELEASE, and bring the TTT1 characters to this import version with the
    least work (ttt1_plan). A file other than the ones known (known_files) is
    checked even when nothing is read from it (B240). pc=False (with
    android, Build Android APK): only what the Android APK needs, no PC
    build, for players who only want the game on their phone."""
    STATE.mkdir(exist_ok=True)
    start_log('Tekken 3 easy setup '+RELEASE)
    # Only run in the unpacked writable application folder, never require admin.
    complete()
    remove_retired()
    date_changed_sources()
    if shutil.disk_usage(ROOT).free<4*1024**3:raise SetupError('Setup needs at least 4 GB of free space in this folder.')
    updating=bool(load_json(STATE/'ready.json'))
    # Tekken 5 DR Content (experimental): ticked, or a DR disc given (the terminal setup).
    dr_content=bool(dr_content or dr_iso)
    given={'disc':str(disc),'ttt1':str(ttt) if include_ttt1 else '',
        'include_ttt1':include_ttt1,'tekken3':str(tekken3 or ''),
        'ttt_cinematics':cinematics,'ttt_disc':str(ttt_disc or ''),'dr_iso':str(dr_iso or ''),'dr_content':dr_content,'android':android,
        'skip_addons':sorted(SKIP_ADDONS)}
    known=known_files() if known is None else known
    new=new_files(given,known)
    # Saved once its files are accepted (B240: a refused one took the place of the install's); before
    # that only for a first setup with the window or the terminal, which offer the answers again.
    if not known and not HEADLESS:save_json(STATE/'last-inputs.json',given)
    # The TTT cinematics come with the TTT1 characters (Jin's red lightning: tools/ttt1_hitspark.py).
    cinematics=cinematics and include_ttt1
    # The TTT PS2 disc, optional with the TTT1 characters: the TTT stages' PS2
    # music, Devil's and Angel's PS2 laser textures, and the endings' music of
    # the TTT cinematics. Missing, an earlier copy of the stages' music stays
    # and the endings play over T3's music.
    if not include_ttt1:ttt_disc=dr_iso=None;dr_content=False
    if not dr_content:dr_iso=None
    # Optional: an unsupported tekken3.zip only costs what it would make
    # (tekken3_without), an unsupported TTT PS2 disc its music, effects and
    # endings' extras (ttt_disc_without), a tektagt.zip moved since the TTT1
    # import a DR character's model (B203); checked now rather than failing
    # at the end of the import. The terminal setup asks whether to go on (the
    # window asked before starting).
    problems=optional_problems(include_ttt1,tekken3,ttt_disc,cinematics,pc,dr_iso,dr_content,ttt1=ttt if include_ttt1 else None,new=new)
    go_on_without(problems)
    if any(p['key']=='tekken3' for p in problems):tekken3=None
    # A disc set aside keeps what it made before (prepare_ttt_ps2_music's keep).
    disc_set_aside=any(p['key']=='ttt_disc' for p in problems)
    if disc_set_aside:ttt_disc=None
    # The DR disc set aside: an earlier version of the DR movesets stays.
    dr_set_aside=any(p['key']=='dr_iso' for p in problems)
    # tektagt.zip set aside for the DR models (B203): the DR import goes on, those characters left out.
    dr_zip=None if any(p['key']=='dr_ttt1' for p in problems) or not include_ttt1 else ttt
    # Checked whenever the cinematics are on (they read it at every setup).
    cinematics_disc=ttt_disc if cinematics else None
    generate=not game_current()
    if generate:
        if disc.is_file():disc=other_region(single_bin(cue_for(disc)))
        validate_disc(disc,updating)
    else:
        log_line(f'Game generated by release {RELEASE}: rebuilding only')
        if 'disc' in new:check_disc(disc)
    plan,steps=ttt1_plan(tekken3,cinematics) if include_ttt1 else ('none',[])
    if include_ttt1:
        log_line(f'TTT1 characters: {plan}, import version {import_version().TTT1_IMPORT_VERSION}'+(' ('+', '.join(steps)+')' if steps else ''))
        if plan=='import':validate_ttt1(ttt,updating)
        elif 'ttt1' in new and dr_zip:validate_ttt1(ttt)
        for module in ('PIL','numpy'):
            try:__import__(module)
            except ImportError as error:raise SetupError(f'The Python module {module} is missing. Run the setup script again (it installs it).') from error
    save_json(STATE/'last-inputs.json',given)
    # Gone until this setup finishes: a setup cut short never looks finished.
    try:(STATE/COMPLETE).unlink()
    except FileNotFoundError:pass
    toolchain=tools()
    env=dict(os.environ)
    env.update(PYTHONUTF8='1',PYTHONNOUSERSITE='1',CMAKE_BUILD_PARALLEL_LEVEL=str(min(8,max(2,os.cpu_count() or 2))))
    if toolchain:
        # Keep compiler setup local to this process; do not modify the system PATH.
        env['PATH']=str(toolchain/'bin')+os.pathsep+env.get('PATH','')
        env.update(PSXRECOMP_TOOLCHAIN_DIR=str(toolchain),RETCOMM_TOOLCHAIN_DIR=str(toolchain))
    if generate:
        emit(message='Preparing your Tekken 3 disc',detail='Generating the game locally. Your files are not uploaded.')
        run([sys.executable,ROOT/'psxrecomp/psxrecomp_cli.py','generate','--project-root',ROOT,
             '--config',ROOT/'game.toml','--disc',disc,'--no-toolchain-download'],environment=env,
            friendly='The game files could not be prepared. Open the setup log for details, then click Try again.')
        # Copied into disc/ by the generation: the converted track is not needed any more.
        remove_tree(STATE/'disc-converted',best_effort=True)
    prepare_textures()
    together=side_by_side()
    log_line(f"{cores()} logical cores, {memory():.0f} GB of memory: the setup's parts "+('two at a time where they can be' if together else 'one after the other'))
    def ttt1_characters():
        if plan=='import':
            emit(message='Adding the TTT1 characters',detail='Importing their models, moves, voices and portraits from your ROM. The first time takes 3 to 6 minutes.')
            command=[sys.executable,ROOT/'tools/ttt1_setup.py','--ttt1',ttt,'--no-rebuild']
            if tekken3:command+=['--tekken3',tekken3]
            run(command,environment=env,progress='TTT1 characters',
                friendly="The TTT1 characters' import could not finish. Open the setup log for details, then click Try again.")
        elif plan=='update':update_ttt1(steps,env)
    def dark_resurrection():
        """The movesets and characters, from the TTT1 catalogue just made (before install_roster)."""
        return prepare_dr(dr_iso,env,keep=dr_set_aside,ttt1=dr_zip)
    def dark_resurrection_off():
        """Unticked: no DR content, in the catalogue nor beside the game."""
        for folder in (ROSTER,INSTALLED):dr_off(folder)
        return False
    def stages_and_music():
        """Before the build: CMakeLists.txt stages the packs from workspace/. Each read from the player's files alone.
        (arcade stages, TTT stages, TTT music, its PS2 version, PS2 effects) ready."""
        arcade=bool(tekken3) and prepare_arcade_stages(tekken3,env,pc)
        # TTT's stages and music come from the same tektagt.zip as the characters.
        ttt_made=prepare_ttt_stages(ttt,env,pc) if include_ttt1 else (False,False)
        # Their PS2 music from the TTT PS2 disc, if given (else an earlier copy goes); Devil's and Angel's PS2 laser textures from the same disc.
        return (arcade,*ttt_made,prepare_ttt_ps2_music(ttt_disc,env,pc,keep=disc_set_aside),
                prepare_ttt_ps2_laser(ttt_disc,env,pc,keep=disc_set_aside))
    if together and plan in ('import','update'):
        # The TTT1 characters, and beside them what waits for nothing they make: the stages and the music, then
        # the study the DR models start from. The first alone can stop the setup.
        def beside_the_characters():
            made=stages_and_music()
            if dr_content and dr_to_make(dr_iso,dr_set_aside,anew=plan=='import'):prepare_dr_models(dr_iso,env,dr_zip)
            return made
        _,made=beside(('characters',ttt1_characters),('stages',beside_the_characters),first='characters')
        dr=None if dr_content else dark_resurrection_off()
    else:
        ttt1_characters()
        if dr_content and together and pc:dr=None   # with the build
        else:dr=dark_resurrection() if dr_content else dark_resurrection_off()
        made=stages_and_music()
    arcade_stages,ttt_stages,ttt_music,ttt_ps2_music,ttt_ps2_laser=made
    if dr is None and not pc:dr=dark_resurrection()
    if not pc:
        # The Android build stages the TTT1 guests, the difficulty levels, the arcade stages
        # and TTT's stages and music from workspace/ itself (CMakeLists.txt).
        if include_ttt1 and not ttt1_current(ROSTER):
            raise SetupError("The TTT1 characters' import is incomplete. Click Try again.")
        # No PC build here: Unknown's ending converter compiled alone (B203).
        if cinematics and cinematics_disc and not FMV_TOOL.is_file():fmv_tool_alone(toolchain,env)
        if cinematics:prepare_cinematics(cinematics_disc,ROSTER,ANDROID_CINEMATICS)
        else:cinematics_off(ANDROID_CINEMATICS)
        save_json(STATE/'android.json',{'release':RELEASE,'ttt1':include_ttt1,'ttt_cinematics':cinematics,'arcade_stages':arcade_stages,
                                        'ttt_stages':ttt_stages,'ttt_music':ttt_music,'ttt_ps2_music':ttt_ps2_music,
                                        'ttt_ps2_laser':ttt_ps2_laser,'dr':dr})
        skip=android_apk(toolchain,env)[1]
        emit('complete',message='Android APK ready',detail='Setup is complete.'+dr_left_out_text(dr_content)+left_out_text(skip))
        return
    # An add-on's own setup step may read the catalogue: it waits for the DR import.
    if dr is None and (not dr_to_make(dr_iso,dr_set_aside) or any(addon_setup(folder) for name,folder in addons() if name not in SKIP_ADDONS)):
        dr=dark_resurrection()
    def game():
        """The build; the add-ons left out of it."""
        skip=prepare_addons(env)
        with kept_mods():build_with_addons(lambda skip:build_game(toolchain,env,include_ttt1,skip),skip)
        if not EXE.is_file():raise SetupError('The game executable was not created.')
        return skip
    def cinematics_from(catalogue):
        if cinematics:prepare_cinematics(cinematics_disc,catalogue)
        else:cinematics_off(CINEMATICS)
    def game_and_cinematics():
        # The cinematics read the TTT1 characters' models, which the DR import leaves as they are.
        skip=game();cinematics_from(ROSTER)
        return skip
    beside_dr=dr is None
    if beside_dr:
        dr_roster()   # from the copy beside the game, before the build moves it aside
        skip,dr=beside(('game',game_and_cinematics),('dark resurrection',dark_resurrection),first='dark resurrection')
    else:skip=game()
    if include_ttt1:
        install_roster()
        if not ttt1_current(INSTALLED):raise SetupError('The TTT1 characters are missing from the finished build. Click Try again.')
    if not beside_dr:cinematics_from(INSTALLED)
    save_json(STATE/'ready.json',{'release':RELEASE,'ttt1':include_ttt1,'exe_sha256':digest(EXE),'ttt_cinematics':cinematics,
                                  'arcade_stages':arcade_stages,'ttt_stages':ttt_stages,'ttt_music':ttt_music,'ttt_ps2_music':ttt_ps2_music,
                                  'ttt_ps2_laser':ttt_ps2_laser,'dr':dr,
                                  'ttt1_import':import_version().TTT1_IMPORT_VERSION if include_ttt1 else None,
                                  'addons':addons_signature(),'addons_left_out':skip})
    # Without the optional files it went on without: the command line given one of them checks it.
    aside={'dr_ttt1':'ttt1'}
    save_json(STATE/COMPLETE,{'release':RELEASE,'inputs':{**given,**{aside.get(p['key'],p['key']):'' for p in problems}}})
    # After ready.json: the PC game plays even if the Android build stops.
    if android:skip=sorted(set(skip)|set(android_apk(toolchain,env,skip)[1]))
    emit('complete',message='Ready to play',detail='Setup is complete.'+dr_left_out_text(dr_content)+left_out_text(skip))

def dr_left_out_text(ticked):
    """Tekken 5 DR Content ticked, and none of it in the game: no disc given, or an import that failed."""
    if not ticked or any(dr_tools()[0].read_stamp(folder) for folder in (ROSTER,INSTALLED)):return ''
    return (' Tekken 5 DR Content is not in the game: to add it, choose your Tekken: Dark Resurrection USA PSP disc '
            'in the setup, then run it again.')

def left_out_text(skip):
    return (' Without the add-on(s) '+', '.join(skip)+': they could not be set up or built with this release'
            f' (details in {STATE/"setup.log"}).') if skip else ''

def build_with_addons(build,skip):
    """build(skip) until it goes through: after a failure, without the add-ons
    whose sources failed (the build's FAILED lines in the setup log), else
    without them all. The ids left out, skip's included."""
    skip=list(skip)
    while True:
        log=STATE/'setup.log';start=log.stat().st_size if log.is_file() else 0
        try:build(skip);return skip
        except SetupError:
            left=[name for name,_ in addons() if name not in skip]
            if not left:raise
            with log.open('rb') as f:f.seek(start);text=f.read().decode('utf-8','replace')
            failed=[name for name in left if re.search(rf'^{LOG_STAMP}FAILED: .*addons/{re.escape(name)}/',text,re.M)]
            out=failed or left
            log_line('The build stopped with the add-on(s) '+', '.join(out)+': building again without them')
            skip+=out

APK=ROOT/'Tekken3Expanded.apk'

def android_apk(toolchain=None,env=None,skip=None):
    """The Android APK of the game just set up: tools/android/make_apk.py,
    its progress shown here and its build output in the setup log. The
    add-ons go in as on PC (their setup steps first, unless skip says those
    already ran). (the APK, the add-ons left out)."""
    sys.path.insert(0,str(ROOT/'tools/android'))
    import make_apk
    if skip is None:skip=prepare_addons(env)
    emit(message='Building the Android APK',detail='The first time downloads the Android tools (about 1 GB).')
    def step(command,environment):
        run(command,environment=environment,progress='Building the Android game',
            friendly='The Android build stopped. Open the setup log for the specific error, then click Try again. Completed work is kept.')
    made=[]
    def build(skip):
        try:made.append(make_apk.build(out=APK,say=lambda message,detail='':emit(message=message,detail=detail),run=step,
                                       toolchain=toolchain,env=env,defines=['TEKKEN3_ADDONS_SKIP='+';'.join(skip)]))
        except make_apk.Stop as error:raise SetupError(str(error)) from error
    skip=build_with_addons(build,skip)
    apk=made[-1]
    log_line(f'Android APK: {apk}')
    emit('apk',message='Android APK ready',detail=f'{apk}\n\n'+make_apk.install_hint(apk)+left_out_text(skip),apk=str(apk))
    return apk,skip

def android_only():
    """--android without --disc: the APK of a game already set up."""
    STATE.mkdir(exist_ok=True)
    start_log('Tekken 3 Android APK '+RELEASE)
    # Never an APK of an older install: the setup's update first, same steps.
    if not ready() and not android_ready():
        if not load_json(STATE/'ready.json'):
            raise SetupError('Choose your game files first (Build Android APK asks for them), then build the APK.')
        update_install()
        log_line('--- Tekken 3 Android APK '+RELEASE)
    else:date_changed_sources()
    skip=android_apk(tools())[1]
    emit('complete',message='Android APK ready',detail=str(APK)+left_out_text(skip))

def update_install():
    """--update: an existing install brought to this version with the files it
    was set up with (.setup/last-inputs.json)."""
    saved=load_json(STATE/'last-inputs.json')
    if not saved or not load_json(STATE/'ready.json'):raise SetupError('No earlier setup was found here. Run the first setup.')
    path=lambda key:Path(saved[key]) if saved.get(key) else Path()
    prepare(path('disc'),path('ttt1'),saved.get('include_ttt1',True),path('tekken3') if saved.get('tekken3') else None,
            saved.get('ttt_cinematics',False),path('ttt_disc') if saved.get('ttt_disc') else None,
            dr_iso=path('dr_iso') if saved.get('dr_iso') else None,
            dr_content=saved.get('dr_content',bool(saved.get('dr_iso'))),known=saved)

# .setup/game.log: what the game writes (the runtime, the mod, the add-ons) from the last start the
# setup made, the one before kept as game.log.1: the file a bug report attaches. Its first line says
# what was started, when and on what. The Windows game has no console: without it, nothing is kept.
def game_log():
    """The new game.log, opened for the game's output after its first line."""
    STATE.mkdir(exist_ok=True);log=STATE/'game.log'
    try:
        if log.is_file():os.replace(log,STATE/'game.log.1')
    except OSError:pass   # still open by a game that runs: written over
    import datetime
    build=str(load_json(STATE/'ready.json').get('exe_sha256',''))[:12] or 'unknown'
    f=log.open('w',encoding='utf-8')
    f.write(f'Tekken 3 Expanded game log; build {build}, setup {RELEASE}; started '
            f'{datetime.datetime.now().astimezone().isoformat(sep=" ",timespec="seconds")}; {platform.platform()}\n')
    f.flush()
    return f

def launch_game(settings=False,no_launcher=False,wait=False):
    """The game opens on its launcher unless the player ticked its "Skip
    launcher on boot"; settings (--settings) opens the launcher even then,
    no_launcher (the command line's play) never. wait: until the game ends,
    its exit code (a launcher sees the game run, and how it ended)."""
    if not ready():raise SetupError('Complete first setup before playing.')
    # Absolute --game and --disc: the runtime looks in the current folder first.
    with game_log() as log:
        game=subprocess.Popen([str(EXE),*(['--launcher'] if settings else ['--no-launcher'] if no_launcher else []),
            '--game',str(ROOT/'game.toml'),'--disc',str(ROOT/'disc/Tekken 3 (USA).cue')],cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            start_new_session=not WINDOWS and not wait)   # closing the setup's terminal leaves the game running
    return game.wait() if wait else None

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--disc',type=Path,help='required, unless --update, or --android builds the APK of a game already set up')
    parser.add_argument('--ttt1',type=Path,default=Path())
    parser.add_argument('--no-ttt1',action='store_true')
    parser.add_argument('--tekken3',type=Path,help='tekken3.zip: the arcade stages, the arcade 2D art and the arcade difficulty levels')
    parser.add_argument('--ttt-cinematics',action='store_true',help="TTT Cinematics, the Tekken Tag Tournament endings")
    parser.add_argument('--ttt-disc',type=Path,help="Tekken Tag Tournament USA PS2 disc: the TTT stages' PS2 music, the PS2 effects, "
                        "and the endings' music, props and Unknown's ending movie")
    parser.add_argument('--dr-iso',type=Path,help="Tekken: Dark Resurrection USA PSP disc (.iso): the Tekken 5 DR Content (implies --dr-content)")
    parser.add_argument('--dr-content',action='store_true',help="Tekken 5 DR Content (experimental; Devil Jin, Feng and Lili, and Jin's, Paul's, King's, Heihachi's and Nina's DR movesets): without it, no DR content")
    parser.add_argument('--ppsspp',help=argparse.SUPPRESS)   # not needed since B258; still accepted, without effect
    parser.add_argument('--wait-for-parent',action='store_true')
    parser.add_argument('--text',action='store_true',help='plain progress lines (terminal setup)')
    parser.add_argument('--play',action='store_true',help='start the game once setup is complete')
    parser.add_argument('--settings',action='store_true',help='with --play: open the launcher even if it is skipped on boot')
    parser.add_argument('--update',action='store_true',help='update an existing install with the files it was set up with')
    parser.add_argument('--android',action='store_true',help='Build Android APK: the APK of the game already set up, updated first')
    parser.add_argument('--android-only',action='store_true',help='Build Android APK with --disc: the Android game alone, without the PC game')
    parser.add_argument('--ask',action='store_true',help="with --text: ask for the files in the terminal, as the setup window does (the earlier setup's offered)")
    args=parser.parse_args()
    if args.ask:
        try:args=parser.parse_args(sys.argv[1:]+terminal_args(ask_inputs(load_json(STATE/'last-inputs.json'))))
        except SetupError as error:print(error,file=sys.stderr);sys.exit(1)
        except KeyboardInterrupt:print();sys.exit(1)
    if not args.disc and not args.update and not args.android:parser.error('--disc is required')
    if args.android_only and not args.disc:parser.error('--android-only needs --disc')
    TEXT=args.text
    # Parent assigns the process to a Job before releasing this handshake.
    if args.wait_for_parent and sys.stdin.readline().strip()!='START':sys.exit(1)
    started=time.monotonic()
    try:
        if args.disc:prepare(args.disc.resolve(),args.ttt1.resolve(),not args.no_ttt1,
                             args.tekken3.resolve() if args.tekken3 else None,
                             args.ttt_cinematics,args.ttt_disc.resolve() if args.ttt_disc else None,
                             android=args.android or args.android_only,pc=not args.android_only,
                             dr_iso=args.dr_iso.resolve() if args.dr_iso else None,dr_content=args.dr_content)
        elif args.android:android_only()
        else:update_install()
    except KeyboardInterrupt:
        log_line(f'Stopped by Ctrl+C after {duration(time.monotonic()-started)}');sys.exit(130)
    except Exception as error:
        if isinstance(error,SetupError):   # said to the player as it is: no Python stack
            if error.__cause__:log_line(f'Cause: {type(error.__cause__).__name__}: {error.__cause__}')
        else:
            import traceback
            log_line(traceback.format_exc())
        emit('error',message=str(error) if isinstance(error,SetupError) else f'Setup stopped unexpectedly. See {STATE/"setup.log"}.')
        log_line(f'Stopped after {duration(time.monotonic()-started)}')
        sys.exit(1)
    log_line(f'Finished in {duration(time.monotonic()-started)}')
    # Android alone keeps workspace/: the next APK builds stage from it.
    if args.text and args.disc and not args.android_only and sys.stdin.isatty():
        try:ask_free_space()
        except KeyboardInterrupt:   # the setup is complete: Ctrl+C keeps the files and does not play
            print('\nThe files are kept.',flush=True);log_line('Terminal setup: free up disk space, Ctrl+C: files kept');sys.exit(130)
    if args.play:launch_game(settings=args.settings)
