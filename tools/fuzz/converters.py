"""converters.py PICKAXE COUNT [SEED [WAY]] : a repository with files that a program converts for git's diff, and that program fails
on some of them. git stops there with an error, and so must pickaxe: the same hits before, the same words, the same code.
WAY is direct or index: every question goes that way, for direct with a path."""
import os, random, re, shutil, subprocess, sys, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
PK=os.path.abspath(sys.argv[1]); GIT=shutil.which("git"); T=tempfile.mkdtemp(prefix="conv-"); rng=random.Random(int(sys.argv[3]) if len(sys.argv)>3 else 1)
WORDS=["foo","bar","return","needle","Zebra"]
def build(n, locked):
    R=os.path.join(T,"r%d"%n); os.makedirs(os.path.join(R,"sub"))
    def g(*a): subprocess.run([GIT,"-C",R,"-c","user.name=t","-c","user.email=t@example.com",*a],check=True,capture_output=True)
    g("init","-q"); open(os.path.join(R,".gitattributes"),"w",newline="\n").write("*.doc diff=doc\n")
    # Fails like a converter that cannot read a file with a password.
    g("config","diff.doc.textconv","sh -c 'if grep -q LOCKED \"$1\"; then echo cannot read this >&2; exit 1; fi; tr a-z A-Z <\"$1\"' -")
    g("add","-A"); g("commit","-qm","attributes")
    # One file per commit: a hit through another file would let git's failure go unseen, see DESIGN.md.
    files={}
    for k in range(60):
        f=rng.choice(["a.txt","b.txt","sub/c.txt","x.doc","sub/y.doc","z.doc"]); t=files.setdefault(f,[])
        if t and rng.random()<.4: t.pop(rng.randrange(len(t)))
        t.insert(rng.randrange(len(t)+1)," ".join(rng.choices(WORDS,k=3))+" %d"%k)
        if f.endswith(".doc"):
            if "LOCKED" in t: t.remove("LOCKED")
            elif rng.random()<locked: t.append("LOCKED")
        open(os.path.join(R,f),"w",newline="\n").write("\n".join(t)+"\n"); g("add","-A"); g("commit","-qm","c%d"%k)
    return R
def query():
    a=[rng.choice(["-S","-G"])+rng.choice(WORDS+["FOO","NEEDLE","foo bar","ZEBRA","nowhere"])]
    a+=rng.choice([[],[],["-n1"],["-n2"],["-n%d"%rng.randint(3,20)]])+rng.choice([[],[],[],["--reverse"],["--skip=3"]])
    a+=rng.choice([["--oneline"],["--format=%h %s"],["--format=%H","-z"],[],["--oneline","-p"],["--stat"]])
    if rng.random()<.1: a.append("--no-textconv")
    # Without a path there is no direct way.
    return a+rng.choice(([] if sys.argv[4:]==["direct"] else [[],[],[]])+[["--","sub"],["--","*.doc"],["--","x.doc","a.txt"]])
def one(x):
    R,a,extra=x; e=dict(os.environ,LC_ALL="C",**extra)
    name=lambda b: re.sub(rb"[^\s']*git-blob-\w+",b"TEMP",b)
    g=subprocess.run([GIT,"-C",R,"log",*a],capture_output=True,env=e,timeout=120); p=subprocess.run([PK,"-C",R,"log",*a],capture_output=True,env=e,timeout=120)
    q=subprocess.run([PK,"-C",R,"log",*a],capture_output=True,env=dict(e,PICKAXE_NO_GIT="1"),timeout=120)
    same=(g.returncode,g.stdout,name(g.stderr))==(p.returncode,p.stdout,name(p.stderr))
    if not same: print("DIFFERENT",a,extra,(g.returncode,g.stdout[-200:],g.stderr[-200:]),(p.returncode,p.stdout[-200:],p.stderr[-200:]),flush=True)
    return ["same" if same else "DIFFERENT","git fails" if g.returncode else "git is fine","by git" if q.returncode==125 else "by pickaxe"]+(["fails, by pickaxe"] if g.returncode and q.returncode!=125 else [])
repos=[build(n,l) for n,l in enumerate([.05,.15,.5,0])]; C=Counter(); todo=[]
for k in range(int(sys.argv[2])):
    e={"PICKAXE_CACHE_DIR":os.path.join(T,"cache%d"%rng.randrange(6))}
    if rng.random()<.6: e["PICKAXE_BATCH"]=rng.choice(["1","3","10","100"])
    if len(sys.argv)>4: e["PICKAXE_WAY"]=sys.argv[4]
    elif rng.random()<.2: e["PICKAXE_WAY"]=rng.choice(["index","direct"])
    todo.append((rng.choice(repos),query(),e))
with ThreadPoolExecutor(4) as ex:
    for r in ex.map(one,todo): C.update(r)
print(dict(C)); shutil.rmtree(T,ignore_errors=True); sys.exit(1 if C["DIFFERENT"] else 0)
