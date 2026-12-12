module barrel(input [7:0] a, input [2:0] s, input dir, output [7:0] y);
  assign y = dir ? (a >> s) : (a << s);
endmodule
