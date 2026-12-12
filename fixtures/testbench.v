module testbench;
  reg [3:0] a, b;
  reg choose;
  wire [4:0] y;
  add_select dut(a, b, choose, y);
  initial begin
    a=4'd11; b=4'd6; choose=1'b1;
    #1; if (y !== 5'd17) $fatal(1,"sum mismatch");
    choose=1'b0;
    #1; if (y !== 5'd13) $fatal(1,"xor mismatch");
    $display("LOGICPILOT_TESTBENCH_PASS");
    $finish;
  end
endmodule
