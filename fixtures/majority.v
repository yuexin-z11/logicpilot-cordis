module majority(input [7:0] p, output [1:0] y);
  wire [3:0] total = {3'b0, p[0]} + {3'b0, p[1]} + {3'b0, p[2]} + {3'b0, p[3]} +
                      {3'b0, p[4]} + {3'b0, p[5]} + {3'b0, p[6]} + {3'b0, p[7]};
  assign y = {total >= 4'd6, total >= 4'd4};
endmodule
