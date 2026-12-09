// 勾齐轮专用测试台：按 +SID 选择一个档位/场景，逐拍做三向对拍
//   DUT 输出 level（RTL 指针差）  vs  TB 独立黄金占用 occ  vs  后端 Python 参考模型
// 每一拍打印一行 RROW；关键节点打印 RCHK；场景结束打印 RROUND_PASS/FAIL。
// SID: 1=R08_HALF(浅·五写+半出回落,收口3)  2=R08_FULL(浅·填满/满写抑制/同拍守恒,收口8)
//      3=R16_TEN(中·十写入队+交错+回落3)     4=R16_FULL(中·填满16+守恒+出8,收口8)
//      5=R32_TWENTY(深·二十写+出8,收口12)   6=R32_FULL(深·填满32+守恒+出12,收口20)
//      7=ISO_SWITCH(无复位切档·邻档禁串)
`timescale 1ns/1ps

module tb_ring_rounds;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] sel = 2'd0;
    reg wr_en = 0;
    reg [7:0] wr_data = 0;
    reg rd_en = 0;

    wire        full, almost_full, empty, almost_empty;
    wire [7:0]  rd_data;
    wire [5:0]  level;

    ring_fifo_top dut (
        .clk(clk), .rst_n(rst_n), .depth_sel(sel),
        .wr_en(wr_en), .wr_data(wr_data),
        .full(full), .almost_full(almost_full),
        .rd_en(rd_en), .rd_data(rd_data),
        .empty(empty), .almost_empty(almost_empty),
        .level(level)
    );

    always #5 clk = ~clk;

    integer sid;
    integer tb_fail;
    integer row_n;
    integer i;
    integer g8, g16, g32;
    reg [127:0] scen_name;

    // 独立黄金占用模型：与 RTL 同语义但用整数计数重写一遍
    function integer gold_step(
        input integer g,
        input integer depth,
        input integer wen,
        input integer ren
    );
        integer dord;
        integer dowr;
        begin
            dord = (ren != 0) && (g > 0);                 // 空态禁读
            dowr = (wen != 0) && ((g < depth) || dord);  // 满态同拍读出可写
            gold_step = g + dowr - dord;
        end
    endfunction

    // 一个时钟拍：等沿、留 NBA 收敛、打印并对拍
    task automatic tick;
        integer exp_lvl;
        integer exp_full;
        integer exp_empty;
        integer depth_sel;
        begin
            @(posedge clk);
            #1;
            if (!rst_n) begin
                g8  = 0;
                g16 = 0;
                g32 = 0;
            end else begin
                g8  = gold_step(g8,  8,  wr_en && (sel == 2'd0), rd_en && (sel == 2'd0));
                g16 = gold_step(g16, 16, wr_en && (sel == 2'd1), rd_en && (sel == 2'd1));
                g32 = gold_step(g32, 32, wr_en && (sel == 2'd2), rd_en && (sel == 2'd2));
            end

            if (sel == 2'd0) begin exp_lvl = g8;  depth_sel = 8;  end
            else if (sel == 2'd1) begin exp_lvl = g16; depth_sel = 16; end
            else begin exp_lvl = g32; depth_sel = 32; end
            exp_empty = (exp_lvl == 0);
            exp_full  = (exp_lvl == depth_sel);

            row_n = row_n + 1;
            $display("RROW b=%0d sel=%0d rst=%0d wr=%0d wd=%02h rd=%0d rdv=%02h full=%0d empty=%0d af=%0d ae=%0d lvl=%0d occ=%0d",
                row_n, sel, rst_n, wr_en, wr_data, rd_en, rd_data,
                full, empty, almost_full, almost_empty, level, exp_lvl);

            if (level !== exp_lvl) begin
                $display("RCHK name=lvl_mismatch b=%0d got=%0d exp=%0d ok=0", row_n, level, exp_lvl);
                tb_fail = tb_fail + 1;
            end
            if (empty !== exp_empty) begin
                $display("RCHK name=empty_axis b=%0d got=%0d exp=%0d ok=0", row_n, empty, exp_empty);
                tb_fail = tb_fail + 1;
            end
            if (full !== exp_full) begin
                $display("RCHK name=full_axis b=%0d got=%0d exp=%0d ok=0", row_n, full, exp_full);
                tb_fail = tb_fail + 1;
            end
        end
    endtask

    task automatic do_reset;
        begin
            rst_n = 0; wr_en = 0; rd_en = 0; wr_data = 0;
            repeat (2) tick;
            rst_n = 1;
            tick;
        end
    endtask

    task automatic wr1(input [7:0] d);
        begin
            wr_en = 1;
            wr_data = d;
            tick;
            wr_en = 0;
        end
    endtask

    task automatic rd1;
        begin
            rd_en = 1;
            tick;
            rd_en = 0;
        end
    endtask

    task automatic idle1;
        begin
            wr_en = 0; rd_en = 0;
            tick;
        end
    endtask

    task automatic chk_lvl(input integer exp, input [127:0] nm);
        begin
            if (level !== exp) begin
                $display("RCHK name=%0s got=%0d exp=%0d ok=0", nm, level, exp);
                tb_fail = tb_fail + 1;
            end else begin
                $display("RCHK name=%0s got=%0d exp=%0d ok=1", nm, level, exp);
            end
        end
    endtask

    task automatic chk_flag(input got, input integer exp, input [127:0] nm);
        begin
            if (got !== exp[0]) begin
                $display("RCHK name=%0s got=%0d exp=%0d ok=0", nm, got, exp);
                tb_fail = tb_fail + 1;
            end else begin
                $display("RCHK name=%0s got=%0d exp=%0d ok=1", nm, got, exp);
            end
        end
    endtask

    initial begin
        sid = 1;
        tb_fail = 0;
        row_n = 0;
        g8 = 0; g16 = 0; g32 = 0;
        scen_name = "R08_HALF";
        $value$plusargs("SID=%d", sid);
        case (sid)
            1: scen_name = "R08_HALF";
            2: scen_name = "R08_FULL";
            3: scen_name = "R16_TEN";
            4: scen_name = "R16_FULL";
            5: scen_name = "R32_TWENTY";
            6: scen_name = "R32_FULL";
            7: scen_name = "ISO_SWITCH";
            default: scen_name = "UNKNOWN";
        endcase
        $display("RROUND begin scen=%0s sid=%0d", scen_name, sid);

        case (sid)
            // ---------- 1) 浅环：空读抑制 + 五写入队 + 半出队回落至 3 ----------
            1: begin
                sel = 2'd0;
                do_reset;
                rd_en = 1; tick; rd_en = 0;
                chk_lvl(0, "A01_empty_read_hold0");
                wr1(8'h10); wr1(8'h11); wr1(8'h12); wr1(8'h13); wr1(8'h14);
                chk_lvl(5, "A03_five_write_level5");
                idle1;
                rd1; rd1;
                chk_lvl(3, "A04_half_dequeue_level3");
                chk_flag(almost_empty, 0, "R08_ae_off_at3_above_line2");
                idle1;
                chk_lvl(3, "R08_HALF_final3");
            end

            // ---------- 2) 浅环：填到满 8 + 满写抑制 + 同拍读写守恒 ----------
            2: begin
                sel = 2'd0;
                do_reset;
                wr1(8'h20); wr1(8'h21); wr1(8'h22);          // 先积 3
                wr1(8'hA0); wr1(8'hA1); wr1(8'hA2); wr1(8'hA3); wr1(8'hA4); // 再写 5 满
                chk_lvl(8, "A05_fill_full_level8");
                chk_flag(full, 1, "A05_full_flag");
                chk_flag(almost_full, 1, "A11_almost_full");
                wr_en = 1; wr_data = 8'hFF; tick; wr_en = 0;
                chk_lvl(8, "A02_full_write_suppress");
                wr_en = 1; wr_data = 8'h55; rd_en = 1; tick;
                wr_en = 0; rd_en = 0;
                chk_lvl(8, "A12_concurrent_conserve8");
                chk_flag(full, 1, "A12_full_still");
                idle1;
                chk_lvl(8, "R08_FULL_final8");
            end

            // ---------- 3) 中环：十写入队 + 交错读写 + 回落至 3 ----------
            3: begin
                sel = 2'd1;
                do_reset;
                wr1(8'h00); wr1(8'h01); wr1(8'h02); wr1(8'h03); wr1(8'h04);
                wr1(8'h05); wr1(8'h06); wr1(8'h07); wr1(8'h08); wr1(8'h09);
                chk_lvl(10, "A07_mid_ten_level10");
                chk_flag(almost_empty, 0, "R16_ae_off_at10");
                wr1(8'h30); rd1;
                wr1(8'h31); rd1;
                wr1(8'h32); rd1;
                wr1(8'h33); rd1;
                chk_lvl(10, "MID_interleave_hold10");
                rd1; rd1; rd1; rd1; rd1; rd1; rd1;           // 10 -> 3
                chk_lvl(3, "MID_half_fallback_level3");
                chk_flag(almost_empty, 1, "R16_ae_at3_line3");
                idle1;
                chk_lvl(3, "R16_TEN_final3");
            end

            // ---------- 4) 中环：填满 16 + 抑制 + 守恒 + 出 8 回落 ----------
            4: begin
                sel = 2'd1;
                do_reset;
                for (i = 0; i < 16; i = i + 1) wr1(i[7:0]);
                chk_lvl(16, "R16_fill_full16");
                chk_flag(full, 1, "R16_full_flag");
                chk_flag(almost_full, 1, "R16_af_line12");
                wr_en = 1; wr_data = 8'hF0; tick; wr_en = 0;
                chk_lvl(16, "R16_full_write_suppress");
                wr_en = 1; wr_data = 8'h66; rd_en = 1; tick;
                wr_en = 0; rd_en = 0;
                chk_lvl(16, "R16_concurrent_conserve16");
                chk_flag(full, 1, "R16_full_still");
                for (i = 0; i < 8; i = i + 1) rd1;
                chk_lvl(8, "R16_read8_final8");
                idle1;
            end

            // ---------- 5) 深环：二十写入队 + 出 8 回落至 12 ----------
            5: begin
                sel = 2'd2;
                do_reset;
                for (i = 0; i < 20; i = i + 1) wr1(8'h40 + i[7:0]);
                chk_lvl(20, "A09_deep_twenty_level20");
                for (i = 0; i < 8; i = i + 1) rd1;
                chk_lvl(12, "A10_deep_fallback_level12");
                idle1;
                chk_lvl(12, "R32_TWENTY_final12");
            end

            // ---------- 6) 深环：填满 32 + 抑制 + 守恒 + 出 12 至 20 ----------
            6: begin
                sel = 2'd2;
                do_reset;
                for (i = 0; i < 32; i = i + 1) wr1(i[7:0]);
                chk_lvl(32, "R32_fill_full32");
                chk_flag(full, 1, "R32_full_flag");
                chk_flag(almost_full, 1, "R32_af_line24");
                wr_en = 1; wr_data = 8'hFF; tick; wr_en = 0;
                chk_lvl(32, "R32_full_write_suppress");
                wr_en = 1; wr_data = 8'h77; rd_en = 1; tick;
                wr_en = 0; rd_en = 0;
                chk_lvl(32, "R32_concurrent_conserve32");
                chk_flag(full, 1, "R32_full_still");
                for (i = 0; i < 12; i = i + 1) rd1;
                chk_lvl(20, "R32_read12_final20");
                idle1;
            end

            // ---------- 7) 邻档禁串：全程不复位切档，浅环占用不得回跳 ----------
            7: begin
                sel = 2'd0;
                do_reset;
                wr1(8'h11); wr1(8'h22); wr1(8'h33); wr1(8'h44); wr1(8'h55);
                chk_lvl(5, "ISO_shallow_loaded5");
                sel = 2'd1; idle1;
                chk_lvl(0, "ISO_mid_fresh0");
                for (i = 0; i < 10; i = i + 1) wr1(i[7:0]);
                chk_lvl(10, "ISO_mid_ten10");
                sel = 2'd2; idle1;
                chk_lvl(0, "ISO_deep_fresh0");
                for (i = 0; i < 20; i = i + 1) wr1(8'h40 + i[7:0]);
                chk_lvl(20, "ISO_deep_twenty20");
                // 切回浅环：浅环队册占用必须仍是 5
                sel = 2'd0; idle1;
                chk_lvl(5, "ISO_shallow_persist_no_jump5");
                rd1; rd1;
                chk_lvl(3, "ISO_shallow_read2_to3");
                // 切回中环：仍是 10
                sel = 2'd1; idle1;
                chk_lvl(10, "ISO_mid_persist10");
                rd1; rd1;
                chk_lvl(8, "ISO_mid_read2_to8");
                // 切回深环：仍是 20，再出 4 笔到 16
                sel = 2'd2; idle1;
                chk_lvl(20, "ISO_deep_persist20");
                rd1; rd1; rd1; rd1;
                chk_lvl(16, "ISO_deep_read4_to16");
                idle1;
            end

            default: begin
                tb_fail = tb_fail + 1;
                $display("RCHK name=bad_sid got=%0d exp=1..7 ok=0", sid);
            end
        endcase

        if (tb_fail == 0) begin
            $display("RROUND_PASS scen=%0s rows=%0d", scen_name, row_n);
        end else begin
            $display("RROUND_FAIL scen=%0s fails=%0d rows=%0d", scen_name, tb_fail, row_n);
        end
        $display("RROUND end scen=%0s fail=%0d", scen_name, tb_fail);
        $finish;
    end
endmodule
