// lat: inferred latch (incomplete if in always @*, must be rejected)
module lat(input en, d, output reg q);
  always @* if (en) q = d;
endmodule
