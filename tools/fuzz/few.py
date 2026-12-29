"""few.py PICKAXE REPO SECONDS SEED [--prints] : searches of a real repository that end after a few hits, through git and through pickaxe.
Many have an option that makes git drop some of the hits, so that more of them have to be found.
--prints: nearly all of them print patches, --stat and the like, in all their forms."""
import os, random, re, shutil, subprocess, sys, tempfile, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import pager, prints
from common import middle, plain_copy
PK,repo,limit,rng=os.path.abspath(sys.argv[1]),sys.argv[2],float(sys.argv[3]),random.Random(int(sys.argv[4])); GIT=shutil.which("git"); C=Counter()
T=tempfile.mkdtemp(prefix="few-"); g=lambda *a: subprocess.run([GIT,"-C",repo,*a],capture_output=True).stdout.decode("utf8","replace")
files=[f for f in g("-c","core.quotepath=off","ls-files").splitlines() if not f.startswith('"')]; words=[]
for f in rng.sample(files,min(80,len(files))):
    try: t=open(os.path.join(repo,f),"rb").read(100000)
    except OSError: continue
    w=re.findall(rb"[A-Za-z_][A-Za-z0-9_]{3,24}",t)
    if w and b"\0" not in t: words+=[x.decode() for x in rng.sample(w,min(4,len(w)))]
dirs=sorted({f.split("/")[0] for f in files if "/" in f}) or ["."]
# Words and people of few commits, and of old ones.
log=[l.split("\0") for l in g("log","-n4000","--format=%an%x00%s").splitlines() if "\0" in l]; rng.shuffle(log)
def drops():
    who,what=rng.choice(log); w=re.findall(r"\w{4,}",what) or ["fix"]
    return rng.choice([["--author="+re.escape(who)],["--grep="+rng.choice(w)],["--grep="+rng.choice(w),"--invert-grep"],["--grep",rng.choice(w),"-i"],["--committer="+who[:4]],
        ["--diff-filter="+rng.choice("AMDRad")],["--diff-filter=A","--stat"],["--author="+re.escape(who),"-p"]])
# Starts far back: along first parents, and into what was merged.
def back(): return "HEAD"+"".join(rng.choice(["~%d"%rng.choice([1,30,200,rng.randint(1,1500)]),"~%d"%rng.randint(1,40),"^2","^2~%d"%rng.randint(1,15),"^"]) for _ in range(rng.choice([1,1,2,3])))
def q():
    w=rng.choice(words); a=[rng.choice(["-S"+w,"-S"+w,"-S"+w[:4],"-G"+w,"-G"+w[:4]+".*\\(","-G^ *"+w,"-G"+w+".*[0-9]+"])]
    # A look without a limit is one for `| head`.
    a+=[rng.choice(["-n%d"%rng.choice([1,1,2,3,5,5,10,20,60]),"-%d"%rng.randint(1,9)])] if rng.random()<.85 else []
    a+=rng.choice([["--oneline"],["--oneline"],["--format=%H"],[],["--oneline","-p"],["--stat"],["--oneline","--name-only"]])
    a+=drops() if rng.random()<.45 else rng.choice([[],[],["--skip=%d"%rng.randint(1,40)],["--reverse"],["--reverse","--skip=%d"%rng.randint(1,30)],["--reverse","--first-parent"],["-i"],["--branches"],["--first-parent"]])
    if rng.random()<.3: a.append(back())
    return a+[os.fsdecode(x) for x in prints.some(rng,"--prints" in sys.argv)]+rng.choice([[],[],[],["--",rng.choice(dirs)],["--",rng.choice(files)]])
def one(k):
    if time.time()>end: return
    a,e,where=k; e={**{k:v for k,v in os.environ.items() if k not in ("TERM","COLUMNS")},"PICKAXE_CACHE_DIR":T,**e}
    ask=lambda p,**more: subprocess.run([p,"log",*a],cwd=where,env={**e,**more},capture_output=True,timeout=40)
    try:   # What the program hands to git is compared as well, but it does not count: there git is compared with git.
        x,y=ask(GIT),ask(PK,PICKAXE_NO_GIT="1"); alone=y.returncode!=125
        if not alone:
            if y.stdout: print("DIFFERENT","printed before it was handed to git",a,flush=True); C["DIFFERENT"]+=1
            y=ask(PK)
    except subprocess.TimeoutExpired as x:
        C["too slow: "+("git" if x.cmd[0]==GIT else "pickaxe")]+=1
        if x.cmd[0]!=GIT: print("SLOW",a,{k:v for k,v in e.items() if k.startswith("PICKAXE")},flush=True)
        return
    ok=(x.returncode,x.stdout)==(y.returncode,y.stdout); C["DIFFERENT" if not ok else "same" if alone else "handed to git"]+=1; C["hits"]+=bool(x.stdout) and alone
    if not ok: print("DIFFERENT","in the copy without a graph" if where==PLAIN else "",a,{k:v for k,v in e.items() if k.startswith(("PICKAXE_","GIT_","TERM")) and k!="PICKAXE_CACHE_DIR"},x.returncode,y.returncode,len(x.stdout),len(y.stdout),y.stderr[-200:],flush=True)
# The same history as an older git leaves it: no commit-graph and no .rev files, and with it half of the questions.
PLAIN=plain_copy(GIT,repo,os.path.join(T,"plain"))
end=time.time()+limit; # The first look to its end, given up early, and the index read bit by bit.
WAYS=[{},{},{},{"PICKAXE_BATCH":"1"},{"PICKAXE_BATCH":"5","PICKAXE_GLANCE":"1","PICKAXE_LOOK":"1","PICKAXE_BET":"1"},{"PICKAXE_BATCH":"40","PICKAXE_PART":"1","PICKAXE_GLANCE":"1","PICKAXE_LOOK":"1","PICKAXE_BET":"1"},{"PICKAXE_GLANCE":"1","PICKAXE_LOOK":"1","PICKAXE_BET":"200000"},
      {"PICKAXE_GLANCE":"60000","PICKAXE_LOOK":"1","PICKAXE_BET":"1"},{"PICKAXE_GLANCE":"400000","PICKAXE_LOOK":"1","PICKAXE_BET":"1","PICKAXE_NO_INDEX":"1"},
      {"PICKAXE_WAY":"newest"},{"PICKAXE_WAY":"newest","PICKAXE_LOOK":"1","PICKAXE_HEAVY":"20000"},
      {"PICKAXE_WAY":"newest","PICKAXE_LOOK":"1","PICKAXE_HEAVY":"20000","PICKAXE_PATIENCE":"1","BLOOD_THREADS":"9"}]
def asked():   # a part of them in a pager, with its settings
    a,e=q(),middle(rng) if rng.random()<.35 else rng.choice(WAYS); more,items=pager.some(rng)
    if more or items: k=a.index("--") if "--" in a else len(a); a[k:k]=[os.fsdecode(x) for g in pager.options(rng) for x in g]
    return a,{**e,**more,**prints.config_variables(items)},rng.choice([repo,PLAIN])
todo=[asked() for _ in range(6000)]
with ThreadPoolExecutor(3) as ex: list(ex.map(one,todo))
print(dict(C)); shutil.rmtree(T,ignore_errors=True); sys.exit(1 if C["DIFFERENT"] else 0)
