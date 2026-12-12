module priority_encode(input [7:0] p, output [2:0] index, output found);
  assign index = p[7] ? 3'd7 : p[6] ? 3'd6 : p[5] ? 3'd5 : p[4] ? 3'd4 :
                 p[3] ? 3'd3 : p[2] ? 3'd2 : p[1] ? 3'd1 : 3'd0;
  assign found = |p;
endmodule
