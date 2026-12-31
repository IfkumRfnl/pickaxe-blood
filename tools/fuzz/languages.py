"""Lines of the languages that git has a rule for, to find what it writes behind the @@ of a hunk. For each its name in
`.gitattributes`, how its files end, and lines: some that the rule takes, some that it nearly takes, and some that it passes over
although they look like it."""

LANGUAGES = {
    "ada": (b".adb", b"""procedure Main is
   procedure Inner (X : Integer) is
function Max(A, B : Integer) return Integer is
FUNCTION Upper return Integer;
package body Thing is
   package P is new Q (Integer);
procedure Two renames One;
   with procedure Put (X : T);
with Ada.Text_IO; use Ada.Text_IO;
protected type Lock is
task body Worker is separate;
task	body Tabs is
   end Main;
   X := X + 1;
begin"""),
    "bash": (b".sh", b"""foo() {
  bar ( ) # with a comment
function baz {
function  qux() (
function name
function
foo(){ echo "$@"; }
case $x in
	inner() {
2nd() {
if foo() then
echo "${x:-foo()}"
}
fi"""),
    "bibtex": (b".bib", b"""@article{knuth84,
@book { spaces2020 ,
@misc{,
  @inproceedings{indented,
@STRING{x = "y"}
  title = "The @ sign{here}",
  author = {A and B},
}
@
text before @article{late,"""),
    "cpp": (b".c", b"""int main(int argc, char **argv)
static inline void *foo(struct bar *b)
label:
  label: /* a jump target */
public:
private: // what follows is
Foo::Foo() : x(1), y(2)
::operator new(size_t n)
:: spaced(void)
struct s {
#define X(a) \\
	return x;
}
default: break;
    int indented(void) {
template <typename T, class U = std::map<T, int>> auto very_long_name_of_a_function(T const &first, U &&second) -> decltype(first + second)
_under(score)
$dollar(sign)"""),
    "csharp": (b".cs", b"""namespace A.B
  public class Foo<T> : Bar
    public async Task<List<int>> Run(int x, string y)
    private int Value { get; set; }
    public string Name
    return new Foo(x)
    if (x) foo (y)
    do something(x)
    int x = 1;
    List<int> list = new List<int>();
    internal sealed partial record R(int A);
    static extern void F();
    @event Handler e
    foreach (var x in y)
    [Test] public void Method()
    new Foo(1)
  }"""),
    "css": (b".css", b""".class, #id {
#id:hover {
@media (max-width: 100px) {
:root {
a:hover {
  color: red;
color: red;
color:
--var: 1px;
[data-x="y"] {
BODY {
  .nested {
0% {
}
/* a comment */"""),
    "dts": (b".dts", b"""/ {
/{
&uart0 {
	uart0: serial@1000 {
	label: node {
	compatible = "x,y";
	status;
	reg = <0x1 0x2>,
/dts-v1/;
#include <a.dtsi>
	&ref: x {
	};
/* & comment"""),
    "elixir": (b".ex", b"""defmodule Foo.Bar do
  def run(x) when x > 1 do
  defp helper(x), do: x
  defmacro unless(a, b) do
  defimpl P, for: X do
  defprotocol Q do
  test "it works" do
  tests "no" do
  default x
  def
  defdelegate a(b)
  @doc "def x"
  end"""),
    "fortran": (b".f90", b"""PROGRAM main
module things
  module procedure one
  MODULE PROCEDURE two
C     comment function x
* program x
  ! subroutine x
      SUBROUTINE foo(a, b)
  real function bar(x)
  pure elemental function baz(x) result(y)
  end subroutine foo
  END PROGRAM main
  end module things
block data stuff
  call function
  x = 'a function b'
  integer :: i
      program 2"""),
    "fountain": (b".fountain", b"""INT. HOUSE - DAY
ext. garden - night
EST. A TOWN
int./ext. car
INT/EXT CAR
i/e. CAR
.FORCED SCENE
..not one
...
INTERIOR
int house
CUT TO:
He walks. Int. nothing.
EXT."""),
    "golang": (b".go", b"""func main() {
func (r *Reader) Read(p []byte) (n int, err error) {
	func inner() {
	f := func(x int) int {
type Foo struct {
type Bar interface {
type Baz struct{}
type Alias = int
	type T struct { x int }
functional
func
type x struct, y interface { a
	return nil
}"""),
    "html": (b".html", b"""<h1>Title</h1>
  <H2 class="x">Two</H2>
<h7>none</h7>
<h1 broken
<header>
<h3
<p><h4>inside</h4></p>
<h6 id=a>x</h6> <h1>again</h1>
<h1/>
</body>
<h5 >space</h5>"""),
    "ini": (b".ini", b"""[section]
  [ indented ]
[a] b = c
[]
[]]
[unclosed
key = [value]
[section "sub"]
; [comment]
#x
name = 1"""),
    "java": (b".java", b"""public class Foo extends Bar {
  public static void main(String[] args) {
  private Map<String, List<int[]>> get(int x) throws E {
  return foo(x);
  return foo(x)
  new Foo(x) {
  if (x) {
  if
  Foo(int x) {
  int x = foo(1);
  void abstractOne(int x);
  @interface Ann {
  enum E { A, B }
  record R(int a) {}
  sealed interface S permits T {
  switch
  <T extends Comparable<? super T>> void sort(List<T> x) {
  else if (x) {
  }"""),
    "kotlin": (b".kt", b"""fun main(args: Array<String>) {
  private suspend fun run() = 1
data class P(val x: Int)
interface I {
object O {
  val fun1 = 2
class
  override fun  toString(): String {
Internal fun x()
  sealed class S
  funny business
}"""),
    "markdown": (b".md", b"""# Title
## Two words ##
   ### three blanks
    #### four blanks
####### seven
#no blank
#	tab
======
text # not
> # quote
- item
###### six
#"""),
    "matlab": (b".m", b"""function y = f(x)
classdef A < handle
  function inner
%% Section one
%%% three
%%%% four
## octave
%%no blank
functions = 1
	classdef
  end
% comment
#
x = 1;"""),
    "objc": (b".mm", b"""@implementation Foo
@interface Bar : NSObject
@protocol P <Q>
- (void)run:(int)x with:(NSString *)y
+ (id) shared {
- (int)y;
  -(IBAction) tap:(id)sender
@end
@property (nonatomic) int x;
static void helper(int x)
int f(int x);
  return foo(x)
  else if (x)
  while
	if (x) {
[self run:1];
}"""),
    "pascal": (b".pas", b"""procedure TForm1.Click(Sender: TObject);
function Max(A, B: Integer): Integer;
class procedure P;
class function F: Integer;
constructor Create;
destructor Destroy; override;
interface
implementation
initialization
finalization
  TFoo = class(TObject)
  R = record
  x := y = class;
  procedure Inner;
begin
end."""),
    "perl": (b".pl", b"""package Foo::Bar;
sub run {
sub proto ($$) {
sub attr : lvalue method {
sub declared;
sub commented { # yes
sub next_line
sub Foo'old {
sub broken { return 1; }
  sub inner {
BEGIN {
END
AUTOLOAD {
BEGINNING {
=head1 NAME
=head2
=cut
my $x = 1;
}"""),
    "php": (b".php", b"""<?php
function foo($x) {
  public static function bar(): int {
  private $x = function () {
abstract class A {
final class B extends A
interface I {
trait T {
enum Suit: string {
class_exists('X');
  $f = fn($x) => $x;
functional();
  final  protected  function  spaced()
}"""),
    "python": (b".py", b"""def main():
class Foo(Bar):
    def method(self, x=1):
    async def fetch(url):
    async	def tabs():
@decorator
    return x
definitely = 1
class_ = 2
def
	def tabbed():
async  for x in y:
    "def not this"
if __name__ == '__main__':
    pass"""),
    "r": (b".R", b"""foo <- function(x) {
bar = function(x, ...) x + 1
  inner.fun<-function(){
.hidden <- function(x) {
x_1 <- functional
[a <- function(x)
_y = function
^z=function
foo -> function
1x <- function(x)
library(stats)
}"""),
    "ruby": (b".rb", b"""class Foo < Bar
  def run(x)
  def self.make
module M
	module N; end
defined?(x)
class
  end
  classes = 1
  define_method(:x) do
def
@def = 1
module"""),
    "rust": (b".rs", b"""pub fn main() {
fn inner<'a>(x: &'a str) -> &'a str {
  pub(crate) async fn run() -> Result<(), Error> {
  pub(in a::b) const fn c() {
impl<T: Clone> Foo for Bar<T> {
impl Foo {
struct S;
pub struct S {
  extern "C" fn callback(x: i32)
extern fn x()
unsafe impl Send for X {}
macro_rules! m {
macro_rules!	n {
trait T: U {
mod tests {
mod other;
let fn_ = 1;
enum E { A, B }
union U {
	structure
}"""),
    "scheme": (b".scm", b"""(define (foo x)
  (define-record-type point
 (def x 1)
  (DEFUN f (x))
   (defun g (x))
    (define-syntax swap!
  (let ((x 1))
(display "x")
  (library (a b)
  (module m
  (struct+ x)
  (definitely x)
  (def*x)
  )
; (define commented)"""),
    "swift": (b".swift", b"""func run(_ x: Int) -> Int {
  public init(x: Int) {
  init?(y: Int)
  init<T>(z: T)
  deinit {
  deinit
@objc func tap() {
  @available(iOS 13, *) public class Foo: Bar {
  subscript(i: Int) -> T {
struct S {
actor A {
  extension B: C {
  functional(x)
  class
  override class func make()
  let x = 1
}"""),
    "tex": (b".tex", b"""\\section{One}
\\subsection{Two}
\\subsubsection*{Three}
\\subsubsubsection{Four}
\\chapter{A chapter}
\\part*{B}
\\part *{C}
\\section[short]{long}
 \\section{indented}
\\paragraph{no}
\\section{Stra\xc3\x9fe \\emph{x}}
Text \\section{x}
\\end{document}"""),
    "default": (b".txt", b"""Heading
_under
$dollar
  indented text
1st
	tab
word
a line that is longer than eighty bytes, so that what is written behind the hunk has to be cut
eighty bytes, with a letter of two at the place where the text is cut off: abcd\xc3\xbc\xc3\xbc\xc3\xbc\xc3\xbc
trailing blanks         \x20
trailing and long, with blanks where it is cut                                       x                x
\xc3\xbcber
{
}

- item"""),
}

LINES = {name: (end, text.split(b"\n")) for name, (end, text) in LANGUAGES.items()}

# Rules that people write themselves, right and wrong.
OWN_RULES = ["^(int .*)$", "^[a-z]+", "!^x\n^(.*)$", "!=\n!;\n^[ \t]*([a-z].*)$", "^((a)|(b.*))$", ".", "()", "(^| )foo(.*)", "^\\s+(\\w+)", "x*$", "[[:upper:]]+",
             "^(def|class).*\n^#.*$", "(.)(.)(.)", "^.{10,20}", "$", "^(\xc3\xbc.*)$", "a|", "\n^x", "^a\n"]
# What a word is to somebody. Some take a line break along, some match nothing at all, and with some it matters where a search begins.
OWN_WORDS = [".", ".", "..", ".*", ".+", "[a-z]+", "[A-Za-z0-9]+", "[^[:space:]]+", "[^[:space:]]", "[[:alnum:]_]+|[^[:space:]]", "[[:alpha:]]+", "[[:punct:]]", "[[:upper:]]?[[:lower:]]*", "\\w+", "\\w+|[^[:space:]]", "\\S+", "\\W+", "\\s+", "",
             "^", "^.", "^[a-z]+|x", "^ *", "$", "e$", "x*", "a|ab|abc", "(a|ab)(c|bcd|x)*", "(f|fo|foo)(o|bar)?", "[^a]", "[^a]+", "[[:space:]]+", "[[:space:]]+[a-z]", "\n", "a\nb", "a\n+", "\\b.", "\\<.", ".\\>", "\\B.", "\\<[a-z]+\\>", "(.)\\1", "[0-9]+|[a-z]",
             "\u00fc", "[\u00fc]+", "[^\u00fc]+", "\u00fc|.", "\u00fc?", "[\u0080-\u07ff]", "[a-\u00fc]+", "  *", "\t", "a{2}", ".{3}", "return|x = 1", "foo", "[{}]", "[-+0-9.e]+[fFlL]?", "-?[_a-zA-Z][-_a-zA-Z0-9]*", "[^<>= \t]+", "\\.", "[a-z]*[0-9]*"]
BROKEN_WORDS = ["(", "[a", "a{2,1}", "*", "[z-a]", "\\"]
BROKEN_RULES = ["(", "[a", "a{2,1}", "!^x", "", "*a"]
