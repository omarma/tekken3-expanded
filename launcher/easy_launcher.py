"""One-time file selection, automatic setup, then direct launch on later opens."""
from pathlib import Path
import ctypes, json, os, queue, subprocess, sys, threading
sys.path.insert(0,str(Path(__file__).resolve().parent))
import setup_backend as backend

SETTINGS='--settings' in sys.argv   # open the game's launcher even if it is skipped on boot
# Build Android APK only: the APK page of a game already prepared, or the
# Android game alone, files asked. The PC setup never builds an APK.
ANDROID_ONLY='--android-only' in sys.argv
# Setup Tekken 3 always opens the setup window; Tekken 3 Expanded (without
# --setup) plays once setup is done.
SETUP='--setup' in sys.argv

# Windows owns the worker tree so Cancel also stops the compilers.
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
        self.kernel=k;self.handle=k.CreateJobObjectW(None,None)
        info=Extended();info.basic.flags=0x2000
        if not self.handle or not k.SetInformationJobObject(self.handle,9,ctypes.byref(info),ctypes.sizeof(info)):
            self.close();raise OSError('Could not create the setup process group.')
    def assign(self,process):
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle,int(process._handle)):
            raise OSError('Could not manage the setup process group.')
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None

FONT='Segoe UI' if os.name=='nt' else 'Helvetica Neue' if sys.platform=='darwin' else 'DejaVu Sans'

def reveal(path):
    if os.name=='nt':os.startfile(str(path))
    else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(path)])

def work_area(window):
    """(x, y, width, height) the window may use: the screen without the taskbar
    (B159: a 720p screen, or 175 % scaling, is shorter than the setup)."""
    if os.name=='nt':
        from ctypes import wintypes
        rect=wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(rect),0):   # SPI_GETWORKAREA
            return rect.left,rect.top,rect.right-rect.left,rect.bottom-rect.top
    scale=window.winfo_fpixels('1i')/96   # macOS menu bar and Dock, Linux panels
    return 0,int(30*scale),window.winfo_screenwidth(),window.winfo_screenheight()-int(110*scale)

def fit_window(req,area,frame):
    """The window's size and place: its natural size, cut to the work area
    less the title bar and borders (frame), centered in it."""
    ax,ay,aw,ah=area;fw,fh=frame
    width=max(1,min(req[0],aw-fw));height=max(1,min(req[1],ah-fh))
    return width,height,ax+max(0,(aw-fw-width)//2),ay+max(0,(ah-fh-height)//2)

def gui(test_hook=None,android_only=False,android_setup=False):
    """android_only: the APK of a game already set up. android_setup: the
    files, then the APK alone (no PC game), for the phone only."""
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    class App:
        def __init__(self):
            self.window=tk.Tk();self.window.title('Tekken 3 — First setup')
            self.window.configure(bg='#11131b')   # resizable: the options scroll, the buttons stay (B159)
            self.job=None;self.process=None;self.events=queue.Queue();self.busy=False
            self.epoch=0;self.completed=False;self.apk=None;self.android_only=android_only
            self.android_setup=android_setup
            s=ttk.Style(self.window);s.theme_use('clam')
            s.configure('.',font=(FONT,10),background='#11131b',foreground='#ececf2')
            s.configure('TFrame',background='#11131b')
            s.configure('TLabel',background='#11131b',foreground='#ececf2')
            s.configure('Muted.TLabel',foreground='#a9adbd')
            s.configure('Title.TLabel',font=(FONT,25,'bold'))
            s.configure('TEntry',fieldbackground='#232735',foreground='#f4f4f7',padding=8)
            s.configure('TButton',background='#2d3242',foreground='#f4f4f7',padding=(14,8),borderwidth=0)
            s.map('TButton',background=[('active','#404758'),('disabled','#20232d')])
            s.configure('Play.TButton',background='#744bd7',font=(FONT,12,'bold'),padding=(20,12))
            s.map('Play.TButton',background=[('active','#8862e8'),('disabled','#393247')])
            s.configure('TCheckbutton',background='#11131b',foreground='#ececf2')
            s.map('TCheckbutton',background=[('active','#11131b')])
            s.configure('TProgressbar',background='#9775ea',troughcolor='#232735',borderwidth=0)
            s.configure('Vertical.TScrollbar',background='#2d3242',troughcolor='#11131b',bordercolor='#11131b',
                        arrowcolor='#a9adbd',lightcolor='#2d3242',darkcolor='#2d3242')
            s.map('Vertical.TScrollbar',background=[('active','#404758')])
            # B159: the status and the buttons are packed first at the bottom, so they
            # always show; the options above them scroll when the screen is too short.
            outer=ttk.Frame(self.window,padding=28);outer.pack(fill='both',expand=True)
            footer=ttk.Frame(outer);footer.pack(side='bottom',fill='x',pady=(12,0))
            root=self.scroll_area(outer)
            ttk.Label(root,text='TEKKEN 3',style='Title.TLabel').pack(anchor='w')
            ttk.Label(root,text='Build the Android version of your game.' if android_only
                      else 'Choose your files. The setup builds the game for your Android phone.' if android_setup
                      else 'Choose your files. The setup takes care of the rest.',
                      style='Muted.TLabel').pack(anchor='w',pady=(4,22))
            saved=backend.load_json(backend.STATE/'last-inputs.json')
            self.disc=tk.StringVar(value=saved.get('disc',''))
            self.ttt=tk.StringVar(value=saved.get('ttt1',''))
            self.ttt1=tk.BooleanVar(value=saved.get('include_ttt1',saved.get('jun',True)))
            self.tekken3=tk.StringVar(value=saved.get('tekken3',''))
            self.cinematics=tk.BooleanVar(value=saved.get('ttt_cinematics',False))
            self.ttt_disc=tk.StringVar(value=saved.get('ttt_disc',''))
            self.dr_iso=tk.StringVar(value=saved.get('dr_iso',''))
            self.dr_content=tk.BooleanVar(value=saved.get('dr_content',bool(saved.get('dr_iso'))))
            self.ppsspp=tk.StringVar(value=saved.get('ppsspp',''))
            self.ppsspp_note=tk.StringVar(value='');self.ppsspp_check=None
            self.controls=[];self.ttt1_controls=[];self.dr_controls=[];self.ppsspp_controls=[]
            if android_only:self.android_page(root)
            else:self.setup_page(root)
            # An earlier setup: up to date (Setup Tekken 3 opened it), or an update needs it.
            done=backend.ready()
            self.updating=not android_setup and not done and bool(backend.load_json(backend.STATE/'ready.json'))
            self.status=tk.StringVar(value='Ready to build the APK' if android_only or android_setup else 'Tekken 3 is set up' if done
                                     else 'An update is ready to install' if self.updating else 'Ready to set up')
            self.detail=tk.StringVar(value=f'It will be saved as {backend.APK.name} in the tekken3-expanded folder.' if android_only or android_setup
                                     else 'No Python or compiler installation needed.' if os.name=='nt'
                                     else 'Your files stay on this Mac.' if sys.platform=='darwin' else 'Your files stay on this computer.')
            ttk.Label(footer,textvariable=self.status,font=(FONT,11,'bold'),wraplength=585).pack(anchor='w')
            ttk.Label(footer,textvariable=self.detail,style='Muted.TLabel',wraplength=585,justify='left').pack(anchor='w',pady=(5,10))
            self.progress=ttk.Progressbar(footer,mode='indeterminate',length=590);self.progress.pack(fill='x',pady=(0,16))
            actions=ttk.Frame(footer);actions.pack(fill='x')
            self.primary=ttk.Button(actions,text='Build Android APK' if android_only or android_setup else 'Update & play' if self.updating else 'Set up & play',
                                    style='Play.TButton',command=self.start)
            self.primary.pack(side='right')
            self.cancel_button=ttk.Button(actions,text='Cancel',command=self.cancel,state='disabled')
            self.cancel_button.pack(side='right',padx=(0,9))
            ttk.Button(actions,text='Open setup log',command=self.open_log).pack(side='left')
            self.window.protocol('WM_DELETE_WINDOW',self.close)
            self.update_ttt1();self.window.after(100,self.poll)
            self.fit(outer,footer)
        def scroll_area(self,parent):
            """A frame that scrolls (scroll bar, mouse wheel, Tab) inside parent's free room."""
            body=ttk.Frame(parent);body.pack(fill='both',expand=True)
            canvas=tk.Canvas(body,bg='#11131b',highlightthickness=0,borderwidth=0)
            bar=ttk.Scrollbar(body,orient='vertical',command=canvas.yview)
            canvas.configure(yscrollcommand=bar.set);canvas.pack(side='left',fill='both',expand=True)
            content=ttk.Frame(canvas);item=canvas.create_window(0,0,window=content,anchor='nw')
            self.canvas=canvas;self.content=content;self.scrollbar=bar
            def layout(event=None):
                canvas.itemconfigure(item,width=canvas.winfo_width())
                canvas.configure(scrollregion=(0,0,content.winfo_reqwidth(),content.winfo_reqheight()))
                overflow=content.winfo_reqheight()>canvas.winfo_height()
                if overflow and not bar.winfo_ismapped():bar.pack(side='right',fill='y',padx=(8,0),before=canvas)
                elif not overflow and bar.winfo_ismapped():bar.pack_forget();canvas.yview_moveto(0)
            content.bind('<Configure>',layout);canvas.bind('<Configure>',layout)
            def wheel(event):
                if not bar.winfo_ismapped():return
                if event.num==4:step=-1
                elif event.num==5:step=1
                elif sys.platform=='darwin':step=-event.delta
                else:step=-event.delta//120 or (-1 if event.delta>0 else 1)
                canvas.yview_scroll(step*3 if os.name=='nt' or event.num in (4,5) else step,'units')
            def follow(event):   # Tab onto an option scrolled out of sight
                widget=event.widget
                if not isinstance(widget,tk.Misc) or not bar.winfo_ismapped() or not str(widget).startswith(str(content)+'.'):return
                top=widget.winfo_rooty()-content.winfo_rooty();bottom=top+widget.winfo_height()
                seen=canvas.canvasy(0);height=canvas.winfo_height();total=max(1,content.winfo_reqheight())
                if top<seen:canvas.yview_moveto(max(0,top-12)/total)
                elif bottom>seen+height:canvas.yview_moveto((bottom+12-height)/total)
            for sequence in ('<MouseWheel>','<Button-4>','<Button-5>'):self.window.bind(sequence,wheel,add='+')
            self.window.bind('<FocusIn>',follow,add='+')
            return content
        def fit(self,outer,footer):
            """B159: the natural size, cut to the screen's free room; the footer (status, buttons) always shows."""
            self.window.update_idletasks()
            # Long check box texts wrap at the width of the file rows instead of widening the window.
            rows=[w for w in self.content.pack_slaves() if w.winfo_class()=='TFrame']
            if rows:
                ttk.Style(self.window).configure('TCheckbutton',wraplength=max(w.winfo_reqwidth() for w in rows)-int(self.window.winfo_fpixels('0.3i')))
                self.window.update_idletasks()
            self.canvas.configure(width=self.content.winfo_reqwidth(),height=self.content.winfo_reqheight())
            self.window.update_idletasks()
            scale=self.window.winfo_fpixels('1i')/96   # title bar and borders, as Windows 11 draws them
            req=(self.window.winfo_reqwidth(),self.window.winfo_reqheight());area=work_area(self.window);frame=(int(16*scale),int(40*scale))
            if req[1]>area[3]-frame[1]:req=(req[0]+self.scrollbar.winfo_reqwidth()+8,req[1])   # room for the scroll bar
            width,height,x,y=fit_window(req,area,frame)
            self.window.geometry(f'{width}x{height}+{x}+{y}')
            pad=outer.winfo_reqheight()-self.canvas.winfo_reqheight()-footer.winfo_reqheight()   # padding and the footer's gap
            self.window.minsize(min(width,int(420*scale)),min(height,pad+footer.winfo_reqheight()+int(90*scale)))
        def setup_page(self,root):
            self.file_row(root,'Tekken 3 · PlayStation disc (USA, Europe or Japan)',self.disc,[('Disc image','*.cue *.bin *.iso')])
            self.check=ttk.Checkbutton(root,text='Include Tekken Tag Tournament Content (TTT1 characters, TTT stages and music)',variable=self.ttt1,command=self.update_ttt1)
            self.check.pack(anchor='w',pady=(18,6));self.controls.append(self.check)
            self.file_row(root,'TTT1 arcade · tektagt.zip',self.ttt,[('Arcade ZIP','*.zip')],ttt1=True)
            # B203: what each optional file gives, in full. tekken3.zip stays with the TTT content: its
            # stages and 2D art need no TTT1 characters in prepare, but no setup has ever been run so,
            # its selector portraits are read by the TTT1 roster, and its difficulty levels by the import.
            self.file_row(root,'Tekken 3 arcade · tekken3.zip (optional)',self.tekken3,[('Arcade ZIP','*.zip')],ttt1=True,
                          note='The arcade stages, the arcade 2D art (HUD lettering, round timer and round marks, selector '
                               'portraits) and the arcade difficulty levels. Read with the Tekken Tag Tournament Content.')
            self.file_row(root,'Tekken Tag Tournament · USA PS2 disc (optional)',
                          self.ttt_disc,[('Disc image','*.cue *.bin *.iso')],ttt1=True,
                          note="The PS2 music of the TTT stages (BGM SELECT: REMIXED) and the PS2 effects: Devil's and Angel's "
                               "lasers, the strong-hit effects of the Mishima and Unknown, Unknown's katana and dagger. With TTT "
                               "Cinematics: the endings' music, Ganryu's bouquet and Unknown's ending movie.")
            # The TTT settings stay together; Tekken 5 DR Content comes after them (B155).
            self.cinematics_check=ttk.Checkbutton(root,text="Add-on: TTT Cinematics",variable=self.cinematics)
            self.cinematics_check.pack(anchor='w',pady=(6,6));self.controls.append(self.cinematics_check);self.ttt1_controls.append(self.cinematics_check)
            # Tekken 5 DR Content (experimental, F34): ticked, the Dark Resurrection content is copied
            # from the player's PSP disc (dr/released.txt). Unticked, none of it.
            self.dr_check=ttk.Checkbutton(root,text="Add-on: Tekken 5 DR Content (experimental: Jin's and Paul's"
                                          " Dark Resurrection movesets, and Devil Jin)",variable=self.dr_content,command=self.update_ttt1)
            self.dr_check.pack(anchor='w',pady=(6,6));self.controls.append(self.dr_check);self.ttt1_controls.append(self.dr_check)
            self.file_row(root,"Tekken: Dark Resurrection · USA PSP disc, copied by Tekken 5 DR Content (needs PPSSPP, installed or portable)",
                              self.dr_iso,[('Disc image','*.iso')],ttt1=True)
            self.dr_controls.extend(w for w in self.ttt1_controls[-2:])
            # B162: PPSSPP's folder, searched for; chosen here when the search misses it (a portable
            # zip, another drive, a Linux package elsewhere). The line under it says which one is used.
            frame=self.file_row(root,'PPSSPP folder (optional: only if the setup does not find your PPSSPP, installed or portable)',
                                self.ppsspp,None,ttt1=True,folder=True)
            self.ppsspp_controls.extend(self.ttt1_controls[-2:])
            ttk.Label(frame,textvariable=self.ppsspp_note,style='Muted.TLabel',wraplength=585,justify='left').pack(anchor='w',pady=(4,0))
            self.ppsspp.trace_add('write',lambda *_:self.check_ppsspp(later=True))
            ttk.Label(root,text='Use your own game files. Nothing is uploaded.\n'+
                      ('Only the Android game is built, for an arm64 phone.\nThe first time also downloads the Android tools (about 1 GB).\n'
                       if self.android_setup else '')+('Tools download automatically; ' if os.name=='nt' else 'Needs cmake, ninja and SDL3 (brew install cmake ninja sdl3); '
                          if sys.platform=='darwin' else 'Needs cmake, ninja and a compiler (Setup Tekken 3.sh checks them); ')
                      +'the first setup with the TTT1 characters takes 10 to 15 minutes.',
                      style='Muted.TLabel',justify='left').pack(anchor='w',pady=(12,20))
        def android_page(self,root):
            ttk.Label(root,text='Your game is set up. This builds the same game for Android phones (arm64),\n'
                      'with the characters and options you chose. The first time downloads the\n'
                      'Android tools (about 1 GB) and takes a while; later builds are quicker.',
                      style='Muted.TLabel',justify='left').pack(anchor='w',pady=(0,20))
        def file_row(self,parent,label,value,types,ttt1=False,folder=False,note=None):
            """note: what the file gives, a muted line under its field."""
            frame=ttk.Frame(parent);frame.pack(fill='x',pady=(0,9))
            ttk.Label(frame,text=label).pack(anchor='w',pady=(0,5))
            row=ttk.Frame(frame);row.pack(fill='x')
            entry=ttk.Entry(row,textvariable=value,width=58);entry.pack(side='left',fill='x',expand=True)
            button=ttk.Button(row,text='Browse',command=lambda:self.browse_folder(value) if folder else self.browse(value,types))
            button.pack(side='right',padx=(9,0))
            if note:ttk.Label(frame,text=note,style='Muted.TLabel',wraplength=585,justify='left').pack(anchor='w',pady=(4,0))
            self.controls.extend((entry,button))
            if ttt1:self.ttt1_controls.extend((entry,button))
            return frame
        def browse(self,value,types):
            selected=filedialog.askopenfilename(parent=self.window,title='Choose your game file',filetypes=types)
            if selected:
                value.set(selected)
                folder=Path(selected).parent
                if not self.ttt.get() and (folder/'tektagt.zip').is_file():self.ttt.set(str(folder/'tektagt.zip'))
                if not self.tekken3.get() and (folder/'tekken3.zip').is_file():self.tekken3.set(str(folder/'tekken3.zip'))
        def browse_folder(self,value):
            selected=filedialog.askdirectory(parent=self.window,title='Choose your PPSSPP folder',mustexist=True,
                                             initialdir=value.get() or None)
            if selected:value.set(str(Path(selected)))
        def check_ppsspp(self,later=False):
            """The line under PPSSPP folder (B162), once typing stops (the search takes a moment)."""
            if self.ppsspp_check:self.window.after_cancel(self.ppsspp_check);self.ppsspp_check=None
            if later:self.ppsspp_check=self.window.after(400,self.check_ppsspp);return
            if not (self.ttt1.get() and self.dr_content.get()):self.ppsspp_note.set('');return
            try:self.ppsspp_note.set(backend.ppsspp_note(self.ppsspp.get().strip())[1])
            except Exception as error:self.ppsspp_note.set('');backend.log_line(f'PPSSPP search: {error}')
        def update_ttt1(self):
            for widget in self.ttt1_controls:widget.configure(state='normal' if self.ttt1.get() and not self.busy else 'disabled')
            # The DR disc's field only with Tekken 5 DR Content ticked.
            for widget in self.dr_controls+self.ppsspp_controls:
                widget.configure(state='normal' if self.ttt1.get() and self.dr_content.get() and not self.busy else 'disabled')
            if hasattr(self,'ppsspp_note'):self.check_ppsspp(later=True)
        def set_busy(self,value):
            self.busy=value
            for widget in self.controls:widget.configure(state='disabled' if value else 'normal')
            self.update_ttt1();self.primary.configure(state='disabled' if value else 'normal')
            self.cancel_button.configure(state='normal' if value else 'disabled')
            if value:self.progress.start(12)
            else:self.progress.stop()
        def start(self):
            if self.android_only and not self.android_setup:
                # An older game is updated first, with the files it was set up with.
                if not backend.ready() and not backend.android_ready() and not self.optional_ok(pc=True):return
                self.status.set('Building the Android APK');self.detail.set('Checking the Android tools…')
            else:
                # An update reads only the files it needs: the disc for a new release,
                # the ROM for a new TTT1 import.
                disc,rom=backend.needs(self.ttt1.get(),self.tekken3.get() or None,self.cinematics.get())
                if disc and not Path(self.disc.get()).is_file():self.detail.set('Choose your Tekken 3 disc image first.');return
                if rom and not Path(self.ttt.get()).is_file():
                    self.detail.set('Choose your TTT1 arcade ZIP, or turn off Include Tekken Tag Tournament Content.');return
                # The optional files (B85): one given but not usable, missing included.
                if not self.optional_ok(pc=not self.android_setup):return
                self.status.set('Starting setup');self.detail.set('Checking your game files…')
            self.set_busy(True)
            self.epoch+=1;epoch=self.epoch;self.completed=False;self.apk=None
            python=Path(sys.executable).with_name('python.exe') if os.name=='nt' else Path(sys.executable)
            command=[str(python),'-I',str(backend.ROOT/'launcher/setup_backend.py'),'--wait-for-parent']
            if self.android_setup:command.append('--android-only')
            if self.android_only and not self.android_setup:command.append('--android')
            elif self.ttt1.get():
                command+=['--disc',self.disc.get(),'--ttt1',self.ttt.get()]
                if self.tekken3.get():command+=['--tekken3',self.tekken3.get()]
                if self.cinematics.get():command.append('--ttt-cinematics')
                if self.ttt_disc.get():command+=['--ttt-disc',self.ttt_disc.get()]
                if self.dr_content.get():
                    command.append('--dr-content')
                    if self.dr_iso.get():command+=['--dr-iso',self.dr_iso.get()]
                    if self.ppsspp.get().strip():command+=['--ppsspp',self.ppsspp.get().strip()]
            else:command+=['--disc',self.disc.get(),'--no-ttt1']
            try:
                self.job=ProcessJob()
                self.process=subprocess.Popen(command,cwd=backend.ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                self.job.assign(self.process)
                self.process.stdin.write('START\n');self.process.stdin.flush();self.process.stdin.close()
                threading.Thread(target=self.read_events,args=(self.process,epoch),daemon=True).start()
            except Exception as error:
                self.cancel();self.status.set('Setup could not start');self.detail.set(str(error))
        def optional_ok(self,pc):
            """An optional file the setup would read but cannot use: the player
            goes on without it, or back to the files. True: start."""
            ttt1=self.ttt1.get()
            self.status.set('Checking your optional files');self.detail.set('');self.window.update_idletasks()
            problems=backend.optional_problems(ttt1,(ttt1 and self.tekken3.get()) or None,(ttt1 and self.ttt_disc.get()) or None,
                                               self.cinematics.get(),pc,(ttt1 and self.dr_content.get() and self.dr_iso.get()) or None,
                                               ttt1 and self.dr_content.get(),self.ppsspp.get().strip() or None,
                                               ttt1=(ttt1 and self.ttt.get().strip()) or None)
            if not problems or self.ask_optional(problems):return True
            names=' and '.join(p['file'] for p in problems)
            self.status.set('Choose another '+names+('' if not self.android_only else ' in Setup Tekken 3'))
            self.detail.set(('Click Browse, or clear the field to set up without it.' if len(problems)==1 else
                             'Click Browse, or clear the fields to set up without them.') if not self.android_only
                            else f'Open Setup Tekken 3 to choose another {names}, then build the APK again.')
            return False
        def ask_optional(self,problems):
            one=len(problems)==1
            dialog=tk.Toplevel(self.window);dialog.withdraw()
            dialog.title('Optional file not usable' if one else 'Optional files not usable')
            dialog.configure(bg='#11131b');dialog.resizable(False,False);dialog.transient(self.window)
            frame=ttk.Frame(dialog,padding=24);frame.pack(fill='both',expand=True)
            ttk.Label(frame,text=('This optional file cannot be used' if one else 'These optional files cannot be used'),
                      font=(FONT,13,'bold')).pack(anchor='w',pady=(0,14))
            for p in problems:
                ttk.Label(frame,text=p['name'],font=(FONT,10,'bold')).pack(anchor='w')
                ttk.Label(frame,text=p['path'],style='Muted.TLabel',wraplength=560).pack(anchor='w',pady=(2,6))
                ttk.Label(frame,text=p['reason']+'\nWithout it, '+p['without'],wraplength=560,justify='left').pack(anchor='w')
                ttk.Label(frame,text=p['expected'],style='Muted.TLabel',wraplength=560,justify='left').pack(anchor='w',pady=(6,16))
            ttk.Label(frame,text=f"Continue without {'it' if one else 'them'}, or go back and choose another file?"
                      if not self.android_only else f"Continue without {'it' if one else 'them'}? (Setup Tekken 3 changes your files.)",
                      font=(FONT,10,'bold'),wraplength=560).pack(anchor='w',pady=(0,16))
            answer=[False]
            def close(value):answer[0]=value;dialog.destroy()
            buttons=ttk.Frame(frame);buttons.pack(fill='x')
            back=ttk.Button(buttons,text='Choose another file' if not self.android_only else 'Cancel',style='Play.TButton',command=lambda:close(False))
            back.pack(side='right')
            ttk.Button(buttons,text=f"Continue without {'it' if one else 'them'}",command=lambda:close(True)).pack(side='right',padx=(0,9))
            dialog.protocol('WM_DELETE_WINDOW',lambda:close(False));dialog.bind('<Escape>',lambda e:close(False))
            dialog.update_idletasks()
            x=self.window.winfo_rootx()+(self.window.winfo_width()-dialog.winfo_reqwidth())//2
            y=self.window.winfo_rooty()+(self.window.winfo_height()-dialog.winfo_reqheight())//3
            dialog.geometry(f'+{max(0,x)}+{max(0,y)}');dialog.deiconify()
            back.focus_set();dialog.grab_set();self.window.wait_window(dialog)
            return answer[0]
        def read_events(self,process,epoch):
            for line in process.stdout:
                try:self.events.put((epoch,json.loads(line)))
                except ValueError:backend.log_line(line.rstrip())
            self.events.put((epoch,{'event':'exit','code':process.wait()}))
        def poll(self):
            try:
                while True:
                    epoch,event=self.events.get_nowait()
                    if epoch!=self.epoch:continue
                    kind=event.get('event')
                    if event.get('message'):self.status.set(event['message'])
                    if event.get('detail'):self.detail.set(event['detail'])
                    if kind=='error':
                        self.detail.set(event.get('message','Setup stopped.'))
                        self.status.set('Setup needs attention');self.primary.configure(text='Try again');self.set_busy(False)
                    elif kind=='complete':self.completed=True
                    elif kind=='apk':self.apk=event
                    elif kind=='exit':
                        if self.job:self.job.close();self.job=None
                        self.process=None;self.set_busy(False)
                        if self.completed and event['code']==0:
                            if self.apk:self.show_apk()
                            if self.android_only or self.android_setup:
                                self.primary.configure(text='Build again');self.status.set('Android APK ready');self.detail.set(self.apk['detail'] if self.apk else '')
                                self.window.after(100,self.poll);return
                            self.offer_free_space()
                            try:backend.launch_game(settings=SETTINGS);self.window.destroy();return
                            except Exception as error:self.status.set('Could not launch the game');self.detail.set(str(error))
                        elif self.status.get()!='Setup needs attention':
                            self.status.set('Setup stopped');self.detail.set('Open the setup log for details, then click Try again.')
                        self.primary.configure(text='Try again')
            except queue.Empty:pass
            self.window.after(100,self.poll)
        def show_apk(self):
            messagebox.showinfo('Android APK ready',self.apk['detail'],parent=self.window)
            try:reveal(Path(self.apk['apk']).parent)
            except Exception as error:backend.log_line(f'Show the APK: {error}')
        def offer_free_space(self):
            try:
                size=backend.spare_size()
                if not backend.offer_free_space(size):return
                if messagebox.askyesno('Free up disk space?',backend.free_space_question(size),icon='warning',default='no',parent=self.window):
                    self.status.set('Freeing up disk space');self.detail.set('Deleting the files only the setup uses…');self.window.update()
                    backend.free_space()
                else:backend.decline_free_space()
            except Exception as error:backend.log_line(f'Free up disk space: {error}')
        def cancel(self):
            self.epoch+=1
            if self.job:self.job.close();self.job=None
            if self.process and self.process.poll() is None:self.process.terminate()
            self.process=None;self.set_busy(False)
            self.status.set('Setup cancelled');self.detail.set('Completed downloads are kept. You can try again whenever you’re ready.')
            self.primary.configure(text='Try again')
        def close(self):
            if self.busy:self.cancel()
            self.window.destroy()
        def open_log(self):
            path=backend.STATE/'setup.log'
            if path.is_file():reveal(path)
            else:self.detail.set('The log appears when setup starts.')
    app=App()
    if test_hook:test_hook(app)
    app.window.mainloop()

if __name__=='__main__':
    if os.name=='nt':
        try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError):pass
    try:
        # Build Android APK: the APK of a game already here (an older one is
        # updated first), else the Android game alone, files asked once.
        if ANDROID_ONLY:
            prepared=backend.ready() or backend.android_ready() or bool(backend.load_json(backend.STATE/'ready.json'))
            gui(android_only=prepared,android_setup=not prepared)
        elif backend.ready() and (not SETUP or SETTINGS):backend.launch_game(settings=SETTINGS)
        else:gui()
    except Exception as error:
        import tkinter as tk
        from tkinter import messagebox
        window=tk.Tk();window.withdraw();messagebox.showerror('Tekken 3',str(error));window.destroy()
