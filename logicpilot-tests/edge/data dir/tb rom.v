// tb_rom: checks every ROM entry (needs rom.hex next to the sources)
`timescale 1ns / 1ps
module tb_rom;
    reg  [1:0] addr;
    wire [7:0] data;
    reg  [7:0] want [0:3];
    integer i, fails;
    rom dut (.addr(addr), .data(data));
    initial begin
        want[0] = 8'h0a; want[1] = 8'h0b; want[2] = 8'h0c; want[3] = 8'h0d;
        fails = 0;
        for (i = 0; i < 4; i = i + 1) begin
            addr = i; #1;
            if (data === want[i]) $display("TEST %0d PASS", i);
            else begin
                fails = fails + 1;
                $display("TEST %0d FAIL expected=0x%02h actual=0x%02h inputs=addr=%0d", i, want[i], data, i);
            end
        end
        if (fails == 0) $display("SUMMARY PASS");
        else            $display("SUMMARY FAIL %0d of 4 failed", fails);
        $finish(0);
    end
endmodule
