// mul4: 4x4 unsigned multiplier, in a folder whose name has spaces
module mul4(input [3:0] a, b, output [7:0] p);
  assign p = a * b;
endmodule
