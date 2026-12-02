// tb_counter4: checks reset, counting, holding with en = 0, wraparound and reset mid-count
`timescale 1ns / 1ps
module tb_counter4;
    reg        clk, rst, en;
    wire [3:0] q;

    integer n, fails, i;

    counter4 dut (.clk(clk), .rst(rst), .en(en), .q(q));

    // 10 ns clock
    initial clk = 0;
    always #5 clk = ~clk;

    // applies `r` and `e`, clocks once, then compares q with `exp`
    task step(input r, input e, input [3:0] exp, input [8*16-1:0] what);
        begin
            @(negedge clk);
            rst = r;
            en  = e;
            @(posedge clk);
            #1;
            if (q === exp)
                $display("TEST %0d PASS", n);
            else begin
                fails = fails + 1;
                $display("TEST %0d FAIL expected=%0d actual=%0d inputs=rst=%0d,en=%0d,step=%0s",
                         n, exp, q, r, e, what);
            end
            n = n + 1;
        end
    endtask

    initial begin
        fails = 0;
        n = 0;
        rst = 0;
        en = 0;

        // reset with en = 0 -> 0
        step(1, 0, 4'd0, "reset");
        // count 1, 2, 3
        step(0, 1, 4'd1, "count");
        step(0, 1, 4'd2, "count");
        step(0, 1, 4'd3, "count");
        // hold at 3 for two cycles with en = 0
        step(0, 0, 4'd3, "hold");
        step(0, 0, 4'd3, "hold");
        // count 4 .. 15
        for (i = 4; i < 16; i = i + 1)
            step(0, 1, i[3:0], "count");
        // 15 + 1 wraps to 0
        step(0, 1, 4'd0, "wrap");
        step(0, 1, 4'd1, "count");
        // reset wins over en = 1
        step(1, 1, 4'd0, "reset_en");

        if (fails == 0) $display("SUMMARY PASS");
        else            $display("SUMMARY FAIL %0d of %0d failed", fails, n);
        $finish(0);
    end
endmodule
