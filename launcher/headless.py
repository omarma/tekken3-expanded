"""Tekken 3 Expanded's command line, for launchers, scripts and shortcuts.

The program beside the setup (Tekken 3 Expanded.exe on Windows, Tekken 3
Expanded.app on macOS, Tekken 3 Expanded.sh on Linux) runs this file when it is
given any option other than --setup and --settings. Without a window and
without a question, it builds the game from the player's files if it is not
built yet or was built from other files, then starts it:

    Tekken 3 Expanded.exe --disc "Tekken 3 (USA).cue" --ttt-rom tektagt.zip
    Tekken 3 Expanded.exe --prepare --disc ...   (build only, as a launcher's setup step)
    Tekken 3 Expanded.exe --play                 (start the game set up here)
    Tekken 3 Expanded.exe --play --launcher=auto (its own launcher first, unless the player skips it on boot)

Each file is one option; the files given describe the whole install (a file
left out is content left out); given no file at all, it keeps the files of
the last setup (an update builds again from them). It prints "progress <0 to 1> <text>"
lines, a file it cannot use as "wrong-input <option> <reason>", the reason of
a failure on its last line, and exits with one of the codes below. Launchers
read recomplauncher.json, which describes this command line.
"""
from __future__ import annotations
from pathlib import Path
import argparse, sys, time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import setup_backend as backend

OK,FAILED,USAGE,WRONG_INPUT,NOT_SET_UP,CANCELLED=0,1,2,3,4,130

# The files, as (option, last-inputs.json key). The option is also the name a
# wrong-input line gives (setup_backend.WrongInput).
FILES=(('disc','disc'),('ttt-rom','ttt1'),('t3-rom','tekken3'),('ttt-ps2','ttt_disc'),('dr-psp','dr_iso'))
# Read only with the Tekken Tag Tournament content, as the setup window greys them without it.
WITH_TTT=('t3-rom','ttt-ps2','dr-psp')

def path_option(text):
    """An empty value (--t3-rom=) is the option left out."""
    return Path(text).expanduser() if text.strip() else None

def parser():
    p=argparse.ArgumentParser(prog='Tekken 3 Expanded',allow_abbrev=False,
        description='Build Tekken 3 Expanded from your own files without a window, then start it. '
                    'Without any option, the program opens the setup window instead.',
        epilog='Exit codes: 0 done, 1 the setup stopped (its reason on the last line), 2 wrong options, '
               '3 a file cannot be used (wrong-input line), 4 the game is not set up here, 130 cancelled. '
               'Details of every run: .setup/setup.log.')
    files=p.add_argument_group('your files (each one optional, except --disc the first time)')
    files.add_argument('--disc',type=path_option,metavar='FILE',
        help='your Tekken 3 PlayStation disc: .cue, .bin or .iso, USA (SLUS-00402), Europe (SCES-01237) or Japan (SLPS-01300)')
    files.add_argument('--ttt-rom','--ttt1',dest='ttt_rom',type=path_option,metavar='ZIP',
        help='your Tekken Tag Tournament arcade ROM (tektagt.zip): the TTT characters, stages and music')
    files.add_argument('--t3-rom','--tekken3',dest='t3_rom',type=path_option,metavar='ZIP',
        help='your Tekken 3 arcade ROM (tekken3.zip): the arcade stages, 2D art and difficulty levels (with --ttt-rom)')
    files.add_argument('--ttt-ps2','--ttt-disc',dest='ttt_ps2',type=path_option,metavar='FILE',
        help="your Tekken Tag Tournament USA PS2 disc (SLUS-20001): .cue, .bin or .iso, the PS2 music and effects, the endings' extras (with --ttt-rom)")
    files.add_argument('--dr-psp','--dr-iso',dest='dr_psp',type=path_option,metavar='ISO',
        help='your Tekken: Dark Resurrection USA PSP disc (ULUS-10139): the Tekken 5 DR content, experimental (with --ttt-rom)')
    files.add_argument('--ppsspp',help=argparse.SUPPRESS)   # not needed since B258; still accepted, without effect
    extras=p.add_argument_group('content and build')
    extras.add_argument('--ttt-cinematics',action='store_true',help='the Tekken Tag Tournament endings (with --ttt-rom)')
    extras.add_argument('--skip-addon',action='append',default=[],metavar='ID',
        help='leave the add-on in addons/ID out of the build (repeat for several)')
    extras.add_argument('--allow-downloads',action='store_true',
        help='Windows: download the build tools (Clang, CMake and Ninja, about 210 MB from GitHub) if they are not here yet')
    modes=p.add_argument_group('what to do (by default: build if needed, then play)')
    modes.add_argument('--prepare',action='store_true',help='build if needed, but do not start the game')
    modes.add_argument('--play',action='store_true',help='start the game (the default); given no file, it is built '
                       'again first if needed, from the files of the last setup')
    modes.add_argument('--launcher',choices=('auto','always','never'),default='never',help="the game's launcher (controls, display, "
                       'audio, mods) before the game: auto opens it unless its "Skip launcher on boot" is ticked (default: never)')
    modes.add_argument('--settings',action='store_true',help='the same as --launcher=always')
    return p

class Progress:
    """setup_backend.REPORT for the command line: "progress <fraction> <text>"
    lines, rising as the setup's steps go by (STEPS, by the start of their text;
    the build's step counter moves it through its own share)."""
    STEPS=(('Checking your game files',.02),('Preparing your disc',.03),('Getting the setup tools',.04),
           ('Unpacking the setup tools',.08),('Preparing your Tekken 3 disc',.10),('Preparing the included mods',.18),
           ('Adding the TTT1 characters',.20),('Updating the TTT1 characters',.20),('Adding the Dark Resurrection',.36),
           ('Skipping the Dark Resurrection',.36),('Preparing the arcade stages',.42),('Skipping the arcade stages',.42),
           ('Preparing the TTT stages',.45),('Skipping the TTT stages',.45),('Preparing the TTT PS2 effects',.50),
           ('Skipping the TTT PS2 effects',.50),('Preparing the add-on',.55),('Preparing the game to build',.58),
           ('Building your game',.62),('Preparing the TTT cinematics',.96))
    # What counts its work, and its share: the DR import's is the wider one when the build runs beside it.
    COUNTED=(('Building your game',.62,.96),('Adding the TTT1 characters',.20,.36),('Adding the Dark Resurrection',.36,.42))
    def __init__(self,out=None):
        self.out=out or sys.stdout;self.fraction=0.0;self.message='';self.last=0.0;self.beside=False;self.second=''
    def line(self,text):
        """A line on the output, if it is still there: a console or a pipe that
        went away (B237) leaves the setup going on, its log keeps every step."""
        if self.out is None:return
        try:print(text,file=self.out,flush=True)
        except (OSError,ValueError) as error:
            self.out=None
            backend.log_line(f'The command line output is gone ({type(error).__name__}: {error}): no more lines there')
    def progress(self,text):
        self.line(f'progress {self.fraction:.2f} {text}')
    def __call__(self,event,data):
        message,detail=data.get('message'),data.get('detail')
        if event=='error':return          # main() prints it last, after anything else
        if event=='complete':
            if detail:self.line('  '+detail)   # what was left out, if anything
            self.fraction=1.0;self.progress(message or 'Ready to play');return
        if data.get('beside'):   # the shorter of two parts that run at the same time: said, the fraction follows the other
            self.beside=True
            if message:self.second=message
            if message or detail and time.monotonic()-self.last>=5:
                self.progress(message or (f'{self.second}: {detail}' if self.second else detail));self.last=time.monotonic()
                if message and detail:self.line('  '+detail)
            return
        if message:
            self.message=message;self.beside=False
            for start,fraction in self.STEPS:
                if message.startswith(start):self.fraction=max(self.fraction,fraction);break
            self.progress(message)
            if detail:self.line('  '+detail)
            self.last=time.monotonic()
            return
        if detail and time.monotonic()-self.last>=5:   # the counters: a line every few seconds is enough
            counter=detail.rpartition(': ')[2].split(' / ')
            if len(counter)==2 and all(x.strip().isdigit() for x in counter) and int(counter[1]):
                for start,low,high in self.COUNTED:
                    if not self.message.startswith(start):continue
                    if self.beside and start=='Adding the Dark Resurrection':high=.96
                    self.fraction=max(self.fraction,low+(high-low)*int(counter[0])/int(counter[1]))
            self.progress(f'{self.message}: {detail}' if self.message else detail)
            self.last=time.monotonic()

def wanted(args):
    """The options as setup_backend.prepare's inputs, in last-inputs.json's form,
    or a usage error (str). The disc may be left out once the game was set up:
    the one the last setup was given, else the copy kept in disc/."""
    if not args.ttt_rom:
        for option in WITH_TTT:
            if getattr(args,option.replace('-','_')):
                return f'--{option} needs --ttt-rom: its content comes with the Tekken Tag Tournament content.'
    disc=args.disc
    if not disc:
        saved=backend.load_json(backend.STATE/'last-inputs.json').get('disc')
        kept=backend.ROOT/'disc/Tekken 3 (USA).cue'
        disc=Path(saved) if saved and Path(saved).is_file() else kept if kept.is_file() else None
        if not disc:return 'Give your Tekken 3 disc with --disc: the game is not set up here yet.'
    resolve=lambda p:str(p.resolve()) if p else ''
    return {'disc':resolve(disc),'ttt1':resolve(args.ttt_rom),'include_ttt1':bool(args.ttt_rom),'tekken3':resolve(args.t3_rom),
            'ttt_cinematics':bool(args.ttt_cinematics and args.ttt_rom),'ttt_disc':resolve(args.ttt_ps2),'dr_iso':resolve(args.dr_psp),
            'dr_content':bool(args.dr_psp),'android':False,'skip_addons':sorted(set(args.skip_addon))}

def missing_file(args):
    """The first file given that is not there: (option, reason), or None."""
    for option,_ in FILES:
        path=getattr(args,option.replace('-','_'))
        if path is None:continue
        if not path.is_file():
            return option,('It is not there (moved, renamed or deleted). Choose it again.' if not path.exists()
                           else 'This is a folder: choose the file itself.')
    return None

def built(inputs):
    """The game here is complete and was set up from exactly these inputs."""
    done=backend.load_json(backend.STATE/backend.COMPLETE)
    return backend.ready() and done.get('release')==backend.RELEASE and done.get('inputs')==inputs

def build(inputs):
    path=lambda key:Path(inputs[key]) if inputs[key] else None
    backend.prepare(Path(inputs['disc']),path('ttt1') or Path(),inputs['include_ttt1'],path('tekken3'),inputs['ttt_cinematics'],
                    path('ttt_disc'),dr_iso=path('dr_iso'),dr_content=inputs['dr_content'])

def update(args):
    """No file given and the game not ready (a new version unpacked over it, a
    source changed): set up again with the files of the last setup."""
    saved=backend.load_json(backend.STATE/'last-inputs.json')
    if not saved or not backend.load_json(backend.STATE/'ready.json'):return False
    backend.SKIP_ADDONS=tuple(args.skip_addon or saved.get('skip_addons',()))
    backend.update_install()
    return True

def for_terminal(text):
    """The setup window's words for a command line."""
    for window,line in (('click Try again','run it again'),('Click Try again','Run it again'),('Choose it, then','Give it again, then'),
                        ('turn off Include Tekken Tag Tournament Content','leave out --ttt-rom')):
        text=text.replace(window,line)
    return text

def run(argv,out=None):
    out=out or sys.stdout
    args=parser().parse_args(argv)     # exits with 2 and its message on stderr
    backend.HEADLESS=True;backend.ALLOW_DOWNLOADS=args.allow_downloads
    backend.SKIP_ADDONS=tuple(sorted(set(args.skip_addon)))
    backend.REPORT=Progress(out)
    say=backend.REPORT.line
    if args.ttt_cinematics and not args.ttt_rom:say('--ttt-cinematics is left out: the TTT endings come with --ttt-rom.')
    files=any(getattr(args,option.replace('-','_')) for option,_ in FILES)
    started=time.monotonic()
    try:
        if files:
            missing=missing_file(args)
            if missing:raise backend.WrongInput(*missing)
            inputs=wanted(args)
            if isinstance(inputs,str):say(f'error: {inputs}');return USAGE
            if built(inputs):backend.REPORT.fraction=1.0;backend.REPORT.progress('Already built')
            else:
                build(inputs)
                backend.log_line(f'Finished in {backend.duration(time.monotonic()-started)}')
        elif backend.ready():
            if args.prepare:backend.REPORT.fraction=1.0;backend.REPORT.progress('Already built')
        elif update(args):backend.log_line(f'Finished in {backend.duration(time.monotonic()-started)}')
        else:
            say('Tekken 3 Expanded is not set up here yet: give your files (--disc, and the others you have), '
                'or start it without options to open the setup window.')
            return NOT_SET_UP
        if args.prepare:return OK
        backend.REPORT.progress('Starting the game')
        launcher='always' if args.settings else args.launcher
        return backend.launch_game(settings=launcher=='always',no_launcher=launcher=='never',wait=True) or OK
    except KeyboardInterrupt:
        backend.log_line(f'Stopped by Ctrl+C after {backend.duration(time.monotonic()-started)}')
        say('Setup cancelled.');return CANCELLED
    except backend.WrongInput as error:
        backend.log_line(f'Refused --{error.input}: {error}')
        say(f'Log: {backend.STATE/"setup.log"}')
        say(f'wrong-input {error.input} {for_terminal(str(error))}');return WRONG_INPUT
    except Exception as error:
        if isinstance(error,backend.SetupError):
            if error.__cause__:backend.log_line(f'Cause: {type(error.__cause__).__name__}: {error.__cause__}')
            reason=str(error)
        else:
            import traceback
            backend.log_line(traceback.format_exc())
            reason=f'The setup stopped unexpectedly ({type(error).__name__}: {error}).'
        backend.log_line(f'ERROR: {reason}')
        backend.log_line(f'Stopped after {backend.duration(time.monotonic()-started)}')
        say(f'Log: {backend.STATE/"setup.log"}')
        say(for_terminal(reason));return FAILED

if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        try:stream.reconfigure(encoding='utf-8',errors='replace',line_buffering=True)
        except (AttributeError,ValueError):pass
    sys.exit(run(sys.argv[1:]))
