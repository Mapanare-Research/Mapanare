; Mapanare's LLVM String is {pointer, byte length}. Flatten the two values
; explicitly at the C boundary so the Windows struct calling convention never
; has to match LLVM's aggregate convention.
target triple = "x86_64-w64-windows-gnu"
declare i64 @host_element(i64,i64,i64,i64,i64,i64,i64,i64,ptr,i64)
declare i64 @host_open_url(ptr,i64)
declare i64 @host_describe_app(i64,i64,ptr,i64,ptr,i64,ptr,i64,ptr,i64)

define i64 @describe_app(i64 %id, i64 %role, {ptr,i64} %title, {ptr,i64} %binary, {ptr,i64} %class, {ptr,i64} %url) {
  %tp = extractvalue {ptr,i64} %title, 0
  %tn = extractvalue {ptr,i64} %title, 1
  %bp = extractvalue {ptr,i64} %binary, 0
  %bn = extractvalue {ptr,i64} %binary, 1
  %cp = extractvalue {ptr,i64} %class, 0
  %cn = extractvalue {ptr,i64} %class, 1
  %up = extractvalue {ptr,i64} %url, 0
  %un = extractvalue {ptr,i64} %url, 1
  %result = call i64 @host_describe_app(i64 %id,i64 %role,ptr %tp,i64 %tn,ptr %bp,i64 %bn,ptr %cp,i64 %cn,ptr %up,i64 %un)
  ret i64 %result
}

define i64 @element(i64 %id, i64 %x, i64 %y, i64 %w, i64 %h, i64 %bg, i64 %fg, i64 %size, {ptr,i64} %caption) {
  %p = extractvalue {ptr,i64} %caption, 0
  %n = extractvalue {ptr,i64} %caption, 1
  %result = call i64 @host_element(i64 %id,i64 %x,i64 %y,i64 %w,i64 %h,i64 %bg,i64 %fg,i64 %size,ptr %p,i64 %n)
  ret i64 %result
}

define i64 @open_url({ptr,i64} %url) {
  %p = extractvalue {ptr,i64} %url, 0
  %n = extractvalue {ptr,i64} %url, 1
  %result = call i64 @host_open_url(ptr %p,i64 %n)
  ret i64 %result
}
