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
    g("config","diff.doc.textconv","awk '/LOCKED/ { print \"cannot read this\" >\"/dev/stderr\"; exit 1 } { print toupper($0) }'")
    g("add","-A"); g("commit","-qm","attributes")
    files={}; write=lambda f: open(os.path.join(R,f),"w",newline="\n").write("\n".join(files[f])+"\n")
    for k in range(30):
        # Several files at once, so that a hit in one meets a failure in another, and files that move or go.
        for f in rng.sample(["a.txt","b.txt","sub/c.txt","x.doc","sub/y.doc","z.doc"],rng.choice([1,1,1,2,3])):
            t=files.setdefault(f,["line %d of %s"%(n,f) for n in range(8)]); what=rng.random()
            if what<.1 and len(files)>2: del files[f]; os.remove(os.path.join(R,f)) if os.path.exists(os.path.join(R,f)) else None; continue
            if what<.2:
                to=rng.choice(["moved%d.txt"%k,"moved%d.doc"%k,"sub/moved%d.doc"%k]); files[to]=files.pop(f)+["moved"]
                if os.path.exists(os.path.join(R,f)): os.remove(os.path.join(R,f))
                write(to); continue
            if len(t)>9 and rng.random()<.4: t.pop(rng.randrange(len(t)))
            t.insert(rng.randrange(len(t)+1)," ".join(rng.choices(WORDS,k=3))+" %d"%k)
            if f.endswith(".doc"):
                if "LOCKED" in t: t.remove("LOCKED")
                elif rng.random()<locked: t.append("LOCKED")
            write(f)
        g("add","-A"); g("commit","-q","--allow-empty","-m","c%d"%k)
    return R
def query():
    a=[rng.choice(["-S","-G"])+rng.choice(WORDS+["FOO","NEEDLE","foo bar","ZEBRA","nowhere"])]
    a+=rng.choice([[],[],["-n1"],["-n2"],["-n%d"%rng.randint(3,20)]])+rng.choice([[],[],[],["--reverse"],["--skip=3"]])
    a+=rng.choice([["--oneline"],["--format=%h %s"],["--format=%H","-z"],[],["--oneline","-p"],["--stat"]])
    if rng.random()<.1: a.append("--no-textconv")
    if rng.random()<.15: a.append(rng.choice(["--diff-filter=A","--diff-filter=M","--grep=c1","--no-renames","--name-only"]))
    # Without a path there is no direct way.
    return a+rng.choice(([] if sys.argv[4:]==["direct"] else [[],[],[]])+[["--","sub"],["--","*.doc"],["--","x.doc","a.txt"]])
def one(x):
    R,a,extra=x; e=dict(os.environ,LC_ALL="C",**extra)
    name=lambda b: re.sub(rb"[^\s']*git-blob-\w+",b"TEMP",b)
    ask=lambda prog,**more: subprocess.run([prog,"-C",R,"log",*a],capture_output=True,env={**e,**more},timeout=120)
    # What the program hands to git is compared as well, but it does not count: there git is compared with git.
    g,p=ask(GIT),ask(PK,PICKAXE_NO_GIT="1"); alone=p.returncode!=125
    if not alone: early=p.stdout; p=ask(PK)
    if not alone and early: print("DIFFERENT","printed before it was handed to git",a,extra,flush=True); return ["DIFFERENT"]
    same=(g.returncode,g.stdout,name(g.stderr))==(p.returncode,p.stdout,name(p.stderr))
    if not same: print("DIFFERENT",a,extra,(g.returncode,g.stdout[-200:],g.stderr[-200:]),(p.returncode,p.stdout[-200:],p.stderr[-200:]),flush=True)
    return ["DIFFERENT" if not same else "same" if alone else "handed to git",*(["git fails" if g.returncode else "git is fine"] if alone else [])]
repos=[build(n,l) for n,l in enumerate([.05,.15,.5,0])]; C=Counter(); todo=[]
for k in range(int(sys.argv[2])):
    e={"PICKAXE_CACHE_DIR":os.path.join(T,"cache%d"%rng.randrange(6))}
    if rng.random()<.6: e["PICKAXE_BATCH"]=rng.choice(["1","3","10","100"])
    if len(sys.argv)>4: e["PICKAXE_WAY"]=sys.argv[4]
    elif rng.random()<.3: e["PICKAXE_WAY"]=rng.choice(["index","direct","newest"])
    todo.append((rng.choice(repos),query(),e))
with ThreadPoolExecutor(4) as ex:
    for r in ex.map(one,todo): C.update(r)
print(dict(C)); shutil.rmtree(T,ignore_errors=True); sys.exit(1 if C["DIFFERENT"] else 0)
