// tb_adder4: checks all 512 (a, b, cin) combinations against a + b + cin
`timescale 1ns / 1ps
module tb_adder4;
    reg  [3:0] a, b;
    reg        cin;
    wire [3:0] sum;
    wire       cout;

    integer n, fails, expected, actual;

    adder4 dut (.a(a), .b(b), .cin(cin), .sum(sum), .cout(cout));

    initial begin
        fails = 0;
        for (n = 0; n < 512; n = n + 1) begin
            // test n -> a = n[8:5], b = n[4:1], cin = n[0]
            {a, b, cin} = n[8:0];
            #1;
            expected = a + b + cin;
            actual   = {cout, sum};
            if (actual === expected)
                $display("TEST %0d PASS", n);
            else begin
                fails = fails + 1;
                $display("TEST %0d FAIL expected=%0d actual=%0d inputs=a=%0d,b=%0d,cin=%0d",
                         n, expected, actual, a, b, cin);
            end
        end
        if (fails == 0) $display("SUMMARY PASS");
        else            $display("SUMMARY FAIL %0d of %0d failed", fails, 512);
        $finish(0);
    end
endmodule
