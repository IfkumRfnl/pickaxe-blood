"""few.py PICKAXE REPO SECONDS SEED [--prints] [--sides] [--stretch | --under-paths] : searches of a real repository that end after a few hits, through git and through pickaxe.
Many have an option that makes git drop some of the hits, so that more of them have to be found.
--prints: nearly all of them print patches, --stat and the like, in all their forms.
--sides: --boundary, --children, --ancestry-path and the like with each of them, and other orders and graphs with some.
--stretch: over a part of the history that ends soon, and most without a limit. There is a full index, and it is given another price now and then.
--under-paths: git prints the hits, or they come backwards, so none can be printed before all are known. With a full index as well. REPO should have
changed-path filters."""
import os, random, re, shutil, subprocess, sys, tempfile, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import ages, orders, pager, prints
from common import middle, plain_copy
PK,repo,limit,rng=os.path.abspath(sys.argv[1]),sys.argv[2],float(sys.argv[3]),random.Random(int(sys.argv[4])); GIT=shutil.which("git"); C=Counter()
os.environ.setdefault("PICKAXE_BACKGROUND","0")
T=tempfile.mkdtemp(prefix="few-"); g=lambda *a: subprocess.run([GIT,"-C",repo,*a],capture_output=True).stdout.decode("utf8","replace")
files=[f for f in g("-c","core.quotepath=off","ls-tree","-r","--name-only","HEAD").splitlines() if not f.startswith('"')]; words=[]
for f in rng.sample(files,min(80,len(files))):
    t=subprocess.run([GIT,"-C",repo,"cat-file","blob","HEAD:"+f],capture_output=True).stdout[:100000]
    w=re.findall(rb"[A-Za-z_][A-Za-z0-9_]{3,24}",t)
    if w and b"\0" not in t: words+=[x.decode() for x in rng.sample(w,min(4,len(w)))]
dirs=sorted({f.split("/")[0] for f in files if "/" in f}) or ["."]
# Words and people of few commits, and of old ones.
log=[l.split("\0") for l in g("log","-n4000","--format=%an%x00%s").splitlines() if "\0" in l]; rng.shuffle(log)
def drops():
    who,what=rng.choice(log); w=re.findall(r"\w{4,}",what) or ["fix"]
    return rng.choice([["--author="+re.escape(who)],["--grep="+rng.choice(w)],["--grep="+rng.choice(w),"--invert-grep"],["--grep",rng.choice(w),"-i"],["--committer="+who[:4]],
        ["-P","--grep=\\b"+rng.choice(w)+"\\b"],["-P","--grep=(?i)"+rng.choice(w)+".*\\w$"],
        # What looks around, what only git can read, and what its library may get wrong.
        ["-P","--grep="+rng.choice(w)[:4]+rng.choice(["(?=\\w)","(?!\\w)","(?= \\w+ing)"])],["-P","--grep=^(?!Merge|Revert).*"+rng.choice(w)],["-P","--grep=(?<n>"+rng.choice(w)[:4]+")"+rng.choice(["","\\w","\\b"])],["-P","--grep=(%s|%s).*\\w+"%(rng.choice(w),rng.choice(w)[:3])],["-P","--author=^\\w+ "+"|".join(re.escape(x) for x in who.split()[-1:])],["--show-signature"],["--format=%h %G?"],
        ["--diff-filter="+rng.choice("AMDRad")],["--diff-filter=A","--stat"],["--author="+re.escape(who),"-p"]])
# Starts far back: along first parents, and into what was merged.
def back(): return "HEAD"+"".join(rng.choice(["~%d"%rng.choice([1,30,200,rng.randint(1,1500)]),"~%d"%rng.randint(1,40),"^2","^2~%d"%rng.randint(1,15),"^"]) for _ in range(rng.choice([1,1,2,3])))
STRETCH,UNDER="--stretch" in sys.argv,"--under-paths" in sys.argv; days=[int(x) for x in g("log","-n3000","--format=%ct").split()]
def stretch():
    tip=rng.choice(["HEAD","HEAD","HEAD~%d"%rng.randint(1,2500),"HEAD~%d^2"%rng.randint(1,300)]); n=rng.choice([1,2,5,5,20,20,60,60,200,200,600])
    day=rng.choice(days); long=rng.choice([3600,86400,86400*7,86400*40])
    # Dates as people write them, near that of a commit, and how long ago it was.
    text=lambda t: ages.Maker(rng,int(time.time()),t).usual()
    if rng.random()<.35:
        return rng.choice([["--since="+text(rng.choice(days[:n+1]))],["--since="+text(rng.choice(days[:n+1]))],["--after="+text(day),"--before="+text(day+long)],["--since="+text(day),"--until="+text(day+long),"--since="+text(day)],["--until="+text(day),"-n%d"%rng.choice([1,3,20])]])
    return rng.choice([["%s~%d..%s"%(tip,n,tip)]]*5+[["^%s~%d"%(tip,n),tip],["%s~%d..%s"%(tip,n,tip),"HEAD~3"],["%s..%s"%(tip,"HEAD~%d"%n)],["%s~%d...%s"%(tip,n,tip)],["--since=@%d"%rng.choice(days[:n+1])],["--since=@%d"%day,"--until=@%d"%(day+long)],
        ["--since=@%d"%day,"HEAD~%d.."%n],["--all","--not",tip+"~%d"%n],["%s^!"%tip]])
def q():
    w=rng.choice(words); a=[rng.choice(["-S"+w,"-S"+w,"-S"+w[:4],"-G"+w,"-G"+w[:4]+".*\\(","-G^ *"+w,"-G"+w+".*[0-9]+"])]
    # A look without a limit is one for `| head`.
    a+=[rng.choice(["-n%d"%rng.choice([1,1,2,3,5,5,10,20,60]),"-%d"%rng.randint(1,9)])] if rng.random()<(.25 if STRETCH else .85) else []
    a+=rng.choice([["--oneline"],["--oneline"],["--format=%H"],[],["--oneline","-p"],["-p","--color","--color-moved"],["--stat"],["--oneline","--name-only"]])
    a+=drops() if rng.random()<.45 else rng.choice([[],[],["--skip=%d"%rng.randint(1,40)],["--reverse"],["--reverse","--skip=%d"%rng.randint(1,30)],["--reverse","--first-parent"],["-i"],["--branches"],["--first-parent"]])
    if UNDER:
        a=a[:1]+rng.choice([["--format=%H"],["--oneline","--stat"]])+rng.choice([drops,drops,lambda: ["--reverse"],lambda: ["--reverse","--skip=%d"%rng.randint(1,30)],lambda: ["--reverse","-n%d"%rng.randint(20,900)],lambda: ["--dirstat"]])()
        if rng.random()<.3: a.append("-n%d"%rng.choice([1,3,5,20]))
        f=rng.choice(files); return a+["--",os.path.dirname(f) if rng.random()<.6 and os.path.dirname(f) else f]
    if STRETCH: a+=stretch()
    elif rng.random()<.3: a.append(back())
    return a+[os.fsdecode(x) for x in prints.some(rng,"--prints" in sys.argv)]+rng.choice([[],[],[],["--",rng.choice(dirs)],["--",rng.choice(files)]])
if "--sides" in sys.argv:
    plain=q
    def q():
        a=plain(); cut=a.index("--") if "--" in a else len(a)
        more=orders.sides(rng,lambda: rng.choice(["HEAD","HEAD~%d"%rng.randint(1,60),"HEAD~%d^2"%rng.randint(1,300)]))
        if "--ancestry-path" in more and not any(".." in x or x.startswith("^") for x in a[:cut]): more.append("^HEAD~%d"%rng.choice([1,5,20,60,200]))
        more+=rng.choice([[],[],["--graph"],["--topo-order"],["--first-parent"],["--all"],["--reverse"]])
        return [x for x in a[:cut] if x!="--reverse" or "--graph" not in more]+more+a[cut:]
def one(k):
    if time.time()>end: return
    a,e,where=k; e={**{k:v for k,v in os.environ.items() if k not in ("TERM","COLUMNS")},"PICKAXE_CACHE_DIR":T,**e}; front,e=prints.as_options(e)
    ask=lambda p,**more: subprocess.run([p,*front,"log",*a],cwd=where,env={**e,**more},capture_output=True,timeout=40)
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
# Where a batch ends before something large that no hit is to wait for, and which files the index has no text of.
def large(): return {k:v for k,v in {"PICKAXE_MOVED":rng.choice([None,"1","3","10"]),"PICKAXE_BULK":rng.choice([None,"1","1","100000"]),"PICKAXE_SHEET":rng.choice([None,"1","3","10"]),"PICKAXE_SOON":rng.choice([None,"1"]),"PICKAXE_PART":rng.choice([None,"1","100000"]),"PICKAXE_HEAVY":rng.choice([None,None,"3000","30000"])}.items() if v}
def asked():   # a part of them in a pager, with its settings
    a,e=q(),middle(rng) if rng.random()<.35 else rng.choice(WAYS); e={**large(),**e} if rng.random()<.5 else e; more,items=pager.some(rng)
    if more or items: k=a.index("--") if "--" in a else len(a); a[k:k]=[os.fsdecode(x) for g in pager.options(rng) for x in g]
    if STRETCH: e={**e,"TZ":rng.choice(ages.ZONES[:12]+ages.ODD_ZONES)}
    return a,{**e,**more,**prints.config_variables(items),**({"FUZZ_FRONT":rng.choice(["1","2","99"])} if items and rng.random()<.4 else {})},rng.choice([repo,PLAIN])
if not (STRETCH or UNDER) and rng.random()<.6:
    for where in (repo,PLAIN): subprocess.run([PK,"log","-Szq_no_such_word"],cwd=where,env={**os.environ,"PICKAXE_CACHE_DIR":T,"PICKAXE_WAY":"index","PICKAXE_BIG_FILE":"5000","PICKAXE_HUGE_FILE":rng.choice(["5000","30000","100000"])},capture_output=True)
if STRETCH or UNDER:
    PRICES=[{"PICKAXE_PRICE":str(p)} for p in (1,20,100,100,300,5000)]; WAYS=[{},{},*PRICES,*({**p,"PICKAXE_LOOK":"1","PICKAXE_BET":"1","PICKAXE_GLANCE":"1"} for p in PRICES)]
    for where in (repo,PLAIN): subprocess.run([PK,"log","-Szq_no_such_word"],cwd=where,env={**os.environ,"PICKAXE_CACHE_DIR":T,"PICKAXE_WAY":"index"},capture_output=True)
todo=[asked() for _ in range(6000)]
with ThreadPoolExecutor(3) as ex: list(ex.map(one,todo))
print(dict(C)); shutil.rmtree(T,ignore_errors=True)
if not C["same"]: print("NOTHING was compared: the program answered none of this itself. Which git comes first on the PATH?")
sys.exit(1 if C["DIFFERENT"] or not C["same"] else 0)
