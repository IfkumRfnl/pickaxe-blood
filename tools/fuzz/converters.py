"""converters.py PICKAXE COUNT [SEED [WAY]] [--jobs N] [--watch PART] : repositories with files that programs convert for git's diff, and such a
program fails on some of them. git stops there with an error, and so must pickaxe: the same hits before, the same words, the same code. Nearly
every question prints something of the files: the patch is about what the programs make of them, and all the rest about the files as they are.
WAY is direct or index: every question goes that way, for direct with a path.

"some hits shown by git": of a part of the questions (--watch 0.2) it is counted how often a git was started for a hit that the program did not
print itself. The git that it finds then writes down when it is called. COUNT is about questions, and each is asked in a few ways."""
import argparse, os, random, re, shutil, subprocess, sys, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import pager, prints
from common import base_env, find_git
p=argparse.ArgumentParser(); p.add_argument("program"); p.add_argument("count",type=int); p.add_argument("seed",type=int,nargs="?",default=1); p.add_argument("way",nargs="?",default="")
p.add_argument("--jobs",type=int,default=4); p.add_argument("--watch",type=float,default=.2); o=p.parse_args()
PK=os.path.abspath(o.program); GIT=find_git("git"); T=tempfile.mkdtemp(prefix="conv-"); rng=random.Random(o.seed)
WORDS=["foo","bar","return","needle","Zebra"]; NAMES=["a.txt","b.txt","sub/c.txt","x.doc","sub/y.doc","z z.doc","p.pdf","sub/q.pdf","n.num","r.raw","m.name","sub/m.name","s.odd","t.nil","\u00fc.pdf"]
ENV=dict(base_env(GIT),GIT_AUTHOR_NAME="A",GIT_AUTHOR_EMAIL="a@example.com",GIT_COMMITTER_NAME="C",GIT_COMMITTER_EMAIL="c@example.com")
# The first fails like a converter that cannot read a file with a password, and has something to say about some others. Then: one whose texts git keeps, with a rule for what stands
# behind the @@; one for files that are called binary; for files that are binary but called texts; one that looks at the name; one
# whose text has a NUL and no end; and one that finds nothing.
DRIVERS={"doc":[("textconv","f() { t=$(cat \"$1\"); case \"$t\" in *LOCKED*) echo \"cannot read $1\" >&2; return 1;; *NOISY*) echo hm >&2;; esac; tr a-z A-Z <\"$1\"; }; f")],
    "pdf":[("textconv","sed 's/^/pdf /' <"),("cachetextconv","true"),("xfuncname","^pdf (line [02468].*)$")], "num":[("textconv","grep -c '' <"),("binary","true")],
    "raw":[("textconv","tr '\\000a-z' '\\nA-Z' <"),("binary","false")], "name":[("textconv","f() { basename \"$1\"; cat \"$1\"; }; f"),("xfuncname","^(.*needle.*)$")],
    "odd":[("textconv","f() { printf 'foo\\000'; cat \"$1\"; printf 'needle\\nfoo'; }; f")], "nil":[("textconv","true")]}
def build(n, locked, noisy):
    R=os.path.join(T,"r%d"%n); os.makedirs(os.path.join(R,"sub")); at=lambda f: os.path.join(R,f)
    def g(*a): return subprocess.run([GIT,"-C",R,*a],check=True,capture_output=True,env=ENV).stdout.decode().strip()
    g("init","-q"); open(at(".gitattributes"),"w",newline="\n").write("".join("*.%s diff=%s\n"%(d,d) for d in DRIVERS)+rng.choice(["","","sub/*.doc -diff\n","sub/*.pdf !diff\n","sub/*.txt diff=raw\n"]))
    for d in DRIVERS:
        for k,v in DRIVERS[d]: g("config","diff.%s.%s"%(d,k),v)
    for k,v in rng.choice([[],[],[("diff.context","1")],[("diff.algorithm",rng.choice(["patience","histogram","minimal"]))],[("diff.pdf.cachetextconv","false")],[("diff.renames","false")],[("diff.renames","copies")],[("diff.renames","copies"),("diff.context","1")],[("core.quotePath","false"),("diff.doc.binary","true")],[("diff.noprefix","true")]]): g("config",k,v)
    g("add","-A"); g("commit","-qm","attributes"); first=g("rev-parse","HEAD"); files={}   # lines, or where a link leads, or None for a submodule
    def drop(f):
        if os.path.lexists(at(f)) and not os.path.isdir(at(f)): os.remove(at(f))
        if files.get(f,"") is None: g("rm","-q","--cached",f)
    def write(f,t,x=False):
        if t is None: g("update-index","--add","--cacheinfo","160000,%s,%s"%(rng.choice([first,g("rev-parse","HEAD")]),f)); return
        if isinstance(t,str): os.symlink(t,at(f)); return
        # Whether git takes a file for a text decides if CR and LF are like LF, when it looks for where a file came from.
        body="\n".join(t)+("\n" if t and not (len(t)%7==0) else ""); open(at(f),"w",newline="").write(body.replace("NUL","\0").replace("\n","\r\n" if ends.get(f) else "\n")); os.chmod(at(f),0o755 if x else 0o644)
    modes={}; ends={}
    for k in range(rng.choice([12,25,40])):
        # Several files at once, so that a hit in one meets a failure in another, and files that move, go or turn into something else.
        for f in rng.sample(NAMES+[f for f in files if f not in NAMES],rng.choice([1,1,2,3,5])):
            t=files.get(f); new=f not in files; what=rng.random(); drop(f)
            if new: ends[f]=rng.random()<.2
            if new or not isinstance(t,list): t=["line %d of %s"%(n,f) for n in range(rng.choice([0,3,8,8,30]))] if new or rng.random()<.6 else t
            elif what<.1: del files[f]; continue
            elif what<.27:
                to=rng.choice(["sub/",""])+"moved%d."%k+(f.split(".")[-1] if rng.random()<.6 else rng.choice([*DRIVERS,"txt"])); del files[f]; ends[to]=ends.get(f,False)!=(rng.random()<.4); f=to
                if rng.random()<.4: files[f]=t; write(f,t,modes.get(f)); continue
            elif what<.33: t=rng.choice([None,"foo/nowhere","bar needle"])
            elif what<.45:
                modes[f]=not modes.get(f)
                if rng.random()<.5: write(f,t,modes[f]); continue
            files[f]=t
            if isinstance(t,list):
                for _ in range(rng.choice([1,1,2,4])):
                    if len(t)>9 and rng.random()<.4: t.pop(rng.randrange(len(t)))
                    t.insert(rng.randrange(len(t)+1),rng.choice([" ".join(rng.choices(WORDS,k=3))+" %d"%k,"bar",""," ".join(rng.choices(WORDS,k=2)),"NUL foo"] if rng.random()<.3 else [" ".join(rng.choices(WORDS,k=3))+" %d"%k]))
                if f.endswith(".doc"):
                    if "LOCKED" in t: t.remove("LOCKED")
                    elif rng.random()<locked: t.append("LOCKED")
                    elif rng.random()<noisy: t.append("NOISY")
            write(f,t,modes.get(f))
        # A submodule is only in git's index, and `add -A` would take it out.
        g("add","-A","--",".",*[":!"+f for f in files if files[f] is None]); g("commit","-q","--allow-empty","-m","c%d"%k)
    return R
FORMS=["-p","-p","-p","--stat","--raw","--name-status","--name-only","--summary","--numstat","--shortstat","--compact-summary","-U0","-U1","-p --stat","-p --raw --numstat","--summary --stat","-p --compact-summary","--patch-with-raw"]
MORE=["--no-textconv","--no-textconv -a","-a","--pickaxe-all","--pickaxe-all","--no-renames","-C","-C20%","-C --name-status","-M30%","-M100%","--full-index","-z","--histogram","--patience","--minimal","--textconv","--inter-hunk-context=9","-l1","--first-parent","-i","--full-diff","--abbrev=12"]
def query():
    a=[rng.choice(["-S","-G"])+rng.choice(WORDS+["FOO","NEEDLE","foo bar","ZEBRA","nowhere","pdf","PDF","line","1","^","moved","\\."])]
    if a[0][:2]=="-S" and rng.random()<.15: a.append("--pickaxe-regex")
    a+=rng.choice([[],[],["-n1"],["-n1"],["-n2"],["-n%d"%rng.randint(3,20)]])+rng.choice([[],[],[],[],["--reverse"],["--skip=3"]])
    a+=rng.choice([["--oneline"],["--format=%h %s"],["--format=%H","-z"],[],["--format="]])
    if rng.random()<.9: a+=rng.choice(FORMS).split()
    if rng.random()<.45: a+=rng.choice(MORE).split()
    if rng.random()<.1: a+=[os.fsdecode(x) for x in prints.some(rng,True)]
    if rng.random()<.1: a.append(rng.choice(["--diff-filter=A","--diff-filter=M","--diff-filter=d","--diff-filter=D","--grep=c1","-W","--word-diff"]))
    # Without a path there is no direct way.
    return a+rng.choice(([] if o.way=="direct" else [[],[],[],[],[]])+[["--","sub"],["--","*.doc"],["--","*.pdf","m.name"],["--","x.doc","a.txt"]])
os.makedirs(os.path.join(T,"bin"))
# A small program and no script, as a script is asked about its version and the settings every time.
open(os.path.join(T,"git.c"),"w").write('#include <fcntl.h>\n#include <stdlib.h>\n#include <string.h>\n#include <unistd.h>\nint main(int c, char **v) { char *to = getenv("CALLS"); if (to && c > 1) { int f = open(to, O_WRONLY | O_CREAT | O_APPEND, 0666); '
    'if (write(f, v[1], strlen(v[1])) < 0 || write(f, "\\n", 1) < 0) return 9; close(f); } setenv("PATH", "%s:/usr/bin:/bin", 1); execv("%s", v); return 9; }\n'%(os.path.dirname(GIT),GIT))
CC=shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
if CC: subprocess.run([CC,"-o",os.path.join(T,"bin/git"),os.path.join(T,"git.c")],check=True)
def one(x):
    R,a,ways,watch,number,seen=x; out=[]
    # The temporary file, or the one in the working tree where git finds it there, and the process that a shell says has crashed: Apple's sed does on some texts.
    name=lambda b: re.sub(rb"(cannot read )(\S*/)?",rb"\1",re.sub(rb"(line \d+:) +\d+ ",rb"\1 PROCESS ",re.sub(rb"[^\s']*git-blob-\w+",b"TEMP",b)))
    front,seen=prints.as_options(seen)
    ask=lambda prog,**more: subprocess.run([prog,"-C",R,*front,"log",*a],capture_output=True,env={**ENV,**seen,**more},timeout=120)
    # What the program hands to git is compared as well, but it does not count: there git is compared with git.
    g=ask(GIT); want=(g.returncode,g.stdout,name(g.stderr))
    for n,e in enumerate(ways):
        q=ask(PK,PICKAXE_NO_GIT="1",**e); alone=q.returncode!=125
        if not alone:
            if q.stdout: print("DIFFERENT","printed before it was handed to git",a,e,flush=True); out.append("DIFFERENT")
            if n: break
            q=ask(PK,**e)
        same=want==(q.returncode,q.stdout,name(q.stderr))
        if not same: print("DIFFERENT",R,*front,"log",a,{**e,**seen},(g.returncode,g.stdout[-200:],g.stderr[-200:]),(q.returncode,q.stdout[-200:],q.stderr[-200:]),flush=True)
        out+=["DIFFERENT" if not same else "same" if alone else "handed to git",*(["git fails" if g.returncode else "git is fine"] if alone else [])]
    if alone and watch and CC:
        calls=os.path.join(T,"calls%d"%number); q=ask(PK,CALLS=calls,PATH=os.path.join(T,"bin")+":"+ENV["PATH"],**ways[0]); said=open(calls).read().split() if os.path.exists(calls) else []
        kind=("a locked file is met" if g.returncode else "nothing fails"); out+=["watched, "+kind]+(["some hits shown by git, "+kind] if "log" in said else [])
        if (q.returncode,q.stdout,name(q.stderr))!=want: print("DIFFERENT",R,*front,"log",a,"watched",ways[0],flush=True); out.append("DIFFERENT")
    return out
C=Counter(); left=o.count; n=0
while left>0 and C["DIFFERENT"]<20:
    # A few repositories at a time, each with its own mixture, and an index that knows little, much or nothing.
    todo=[]; repos=[]
    for locked,noisy in rng.sample([(0,0),(0,0),(.02,0),(.05,0),(.2,0),(.5,0),(.1,.05),(.03,.1)],2): repos.append(build(n,locked,noisy)); n+=1
    for k in range(min(left,240)):
        ways=[]
        for w in range(rng.choice([4,6,8])):
            e={"PICKAXE_CACHE_DIR":os.path.join(T,"cache%d"%(n*10+rng.randrange(6)))} if rng.random()<.88 else {"PICKAXE_NO_INDEX":"1"}
            if rng.random()<.5: e["PICKAXE_BATCH"]=rng.choice(["1","3","10","100"])
            if rng.random()<.3: e["PICKAXE_CANVAS"]=rng.choice(["1","300","3000"])
            if rng.random()<.2: e.update(PICKAXE_LOOK="1",PICKAXE_HEAVY=rng.choice(["1","300","3000"]))
            if rng.random()<.2: e.update(PICKAXE_LOOK="1",PICKAXE_GLANCE=rng.choice(["1","3000"]),PICKAXE_BET=rng.choice(["1","3000","20000"]))
            if rng.random()<.1: e["PICKAXE_NEIGHBOUR"]=rng.choice(["1","2"])
            if rng.random()<.1: e["PICKAXE_TEXTS"]=rng.choice(["1","500"])
            if o.way: e["PICKAXE_WAY"]=o.way
            elif rng.random()<.4: e["PICKAXE_WAY"]=rng.choice(["index","direct","newest"])
            ways.append(e)
        # A part of them in a pager: then the patches, which may be of converted files, are in colour.
        a=query(); more,items=pager.some(rng)
        if more or items: at=a.index("--") if "--" in a else len(a); a[at:at]=[os.fsdecode(x) for g in pager.options(rng) for x in g]
        # The first commit is no hit then, unless --root says so.
        if rng.random()<.1:
            items=items+[("log.showRoot","no")]
            if rng.random()<.7: a.insert(0,"--root")
        # Another program for some files, in front of `log`.
        front={}
        if rng.random()<.3:
            for d in rng.sample(sorted(DRIVERS),rng.choice([1,1,2])): items=items+[("diff.%s.%s"%(d,k),v) for k,v in DRIVERS[rng.choice(sorted(DRIVERS))]]
        if items and rng.random()<.7: front={"FUZZ_FRONT":rng.choice(["1","2","99","99"])}
        todo.append((rng.choice(repos),a,ways,rng.random()<o.watch,left-k,{**more,**prints.config_variables(items),**front}))
    left-=len(todo)
    with ThreadPoolExecutor(o.jobs) as ex:
        for r in ex.map(one,todo): C.update(r)
    if not C["DIFFERENT"]:
        for R in repos: shutil.rmtree(R,ignore_errors=True)
print(dict(sorted(C.items())))
if C["DIFFERENT"]: print("the repositories are kept in",T)
else: shutil.rmtree(T,ignore_errors=True)
if not C["same"]: print("NOTHING was compared: the program answered none of this itself. Which git comes first on the PATH?")
sys.exit(1 if C["DIFFERENT"] or not C["same"] else 0)
