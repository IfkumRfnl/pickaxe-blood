"""folders.py PICKAXE COUNT : folders spelled in other ways than on the disk, through git and through pickaxe. For Windows and macOS."""
import os, random, subprocess, sys, tempfile, shutil
os.environ.setdefault("PICKAXE_BACKGROUND","0")
from collections import Counter
PK=os.path.abspath(sys.argv[1]); GIT=shutil.which("git"); T=tempfile.mkdtemp(prefix="case-"); R=os.path.join(T,"Repo"); rng=random.Random(4)
def g(*a): subprocess.run([GIT,"-C",R,"-c","user.name=t","-c","user.email=t@example.com",*a],check=True,capture_output=True)
os.makedirs(os.path.join(R,"Src","Deep Folder","ü")); g("init","-q")
F=["Src/a.txt","Src/B.txt","Src/Deep Folder/c.txt","Src/Deep Folder/ü/d.txt","top.txt"]
for k in range(12):
    for f in rng.sample(F,2): open(os.path.join(R,f),"a",encoding="utf8").write("word%d foo\n"%(k%4))
    g("add","-A"); g("commit","-qm","c%d"%k)
# Settings that hold only in a folder of a certain name.
H=os.path.join(T,"home"); os.makedirs(H); real=os.path.realpath(T).replace("\\","/")
open(os.path.join(H,"inc"),"w").write("[log]\n\tdate = short\n")
CONFIGS=["",*('[includeIf "%s"]\n\tpath = inc\n'%c for c in ["gitdir:**/Repo/","gitdir:**/repo/","gitdir:**/repo/.git","gitdir/i:**/repo/","gitdir:%s/Repo/"%real,"gitdir:%s/repo/"%real.lower(),"gitdir:**/ü/**"])]
def mix(s): return s.lower() if rng.random()<.5 else "".join(rng.choice([c.upper(),c.lower(),c]) for c in s)
def run(p,args,cwd,**k): r=subprocess.run([p,*args],cwd=cwd,capture_output=True,env=dict(os.environ,PICKAXE_CACHE_DIR=os.path.join(T,"cache"),HOME=H,**k)); return r.returncode,r.stdout
c=Counter(); D=["Src","Src/Deep Folder","Src/Deep Folder/ü","."]
for k in range(int(sys.argv[2])):
    # The second half with all in a pack that has no .rev file, as gits before 2.41 leave it.
    if k==int(sys.argv[2])//2: g("-c","pack.writeReverseIndex=false","repack","-adq")
    config=rng.choice(CONFIGS); open(os.path.join(H,".gitconfig"),"w",encoding="utf8").write(config)
    d=rng.choice(D); d=rng.choice([d,mix(d)]); q=[rng.choice(["-Sword1","-Sfoo","-Gword[23]"]),"--format=%s %ad"]+rng.choice([[],["--","."],["--","a.txt"],["--","A.TXT"],["--",".."],["--","../top.txt"],["--",":/Src"],["--",":(icase)SRC/A.txt"],["--","c.txt","ü/d.txt"]])
    how=rng.choice(["-C","cwd","abs","abs"]); full=os.path.join(R,d) if rng.random()<.4 else os.path.join(T,mix("Repo"),d)
    args,cwd=((["-C",d],R) if how=="-C" else (["-C",full],T) if how=="abs" else ([],full))
    want=run(GIT,args+["log"]+q,cwd); got=run(PK,args+["log"]+q,cwd); own=run(PK,args+["log"]+q,cwd,PICKAXE_NO_GIT="1")
    ok=want==got and own[0] in(125,want[0]) and (own[0]==125 or own==want); c["same" if ok else "DIFFERENT"]+=1; c["by pickaxe" if own[0]!=125 else "by git"]+=1; c["with hits"]+=bool(want[1])
    if not ok: print("DIFFERENT",repr(config),how,args,cwd,q,want,got)
print(dict(c)); shutil.rmtree(T,ignore_errors=True)
